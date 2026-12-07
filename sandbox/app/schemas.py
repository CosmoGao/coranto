import re
from typing import Annotated, Literal

import regex
from cssselect import SelectorError, parse
from cssselect.parser import (
    Attrib,
    Class,
    CombinedSelector,
    Element,
    Function,
    Hash,
    Negation,
    Pseudo,
    parse_series,
)
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from app.config import MAX_XHR

Url = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
Selector = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Delay = Annotated[int, Field(ge=0, le=3000)]
HeaderValue = Annotated[SecretStr, Field(min_length=1, max_length=4096)]
HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,128}")
HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


CSS_ATTRIBUTES = {
    "id",
    "class",
    "href",
    "src",
    "datetime",
    "title",
    "content",
    "role",
    "aria-label",
    "itemprop",
}


def _valid_compound(tree, *, inside_not: bool = False) -> bool:
    if isinstance(tree, Element):
        return tree.namespace is None
    if isinstance(tree, Attrib):
        if (
            tree.namespace is not None
            or tree.operator not in {"exists", "=", "~=", "|=", "^=", "$=", "*="}
            or not (tree.attrib in CSS_ATTRIBUTES or tree.attrib.startswith("data-"))
        ):
            return False
    elif isinstance(tree, Pseudo) and not inside_not:
        if tree.ident not in {"first-child", "last-child"}:
            return False
    elif isinstance(tree, Function) and not inside_not:
        if tree.name != "nth-child" or any(abs(n) > 1000 for n in parse_series(tree.arguments)):
            return False
    elif isinstance(tree, Negation) and not inside_not:
        if not _valid_compound(tree.subselector, inside_not=True):
            return False
    elif not isinstance(tree, Class | Hash):
        return False
    return _valid_compound(tree.selector, inside_not=inside_not)


def _selector(value: str | None) -> str | None:
    if value is None:
        return value
    try:
        selectors = parse(value)
        if len(selectors) != 1 or selectors[0].pseudo_element or ">>" in value:
            raise ValueError
        tree = selectors[0].parsed_tree
        for _ in range(12):
            if not isinstance(tree, CombinedSelector):
                break
            if tree.combinator not in {" ", ">", "+", "~"} or not _valid_compound(
                tree.subselector
            ):
                raise ValueError
            tree = tree.selector
        if not _valid_compound(tree):
            raise ValueError
    except (SelectorError, ValueError, OverflowError):
        raise ValueError("invalid selector") from None
    return value


class WaitSelector(Data):
    type: Literal["wait_selector"]
    selector: Selector

    validate_selector = field_validator("selector")(_selector)


class Scroll(Data):
    type: Literal["scroll"]
    times: Annotated[int, Field(ge=1, le=5)] = 1
    delay_ms: Delay = 0


class Click(Data):
    type: Literal["click"]
    selector: Selector
    wait_after_ms: Delay = 0

    validate_selector = field_validator("selector")(_selector)


class Wait(Data):
    type: Literal["wait_ms"]
    ms: Delay


RenderAction = Annotated[WaitSelector | Scroll | Click | Wait, Field(discriminator="type")]


class Credentials(Data):
    headers: dict[str, HeaderValue] = Field(default_factory=dict, max_length=20)
    cookies: dict[str, HeaderValue] = Field(default_factory=dict, max_length=20)

    @field_validator("headers", "cookies")
    @classmethod
    def valid_fields(cls, fields, info):
        for name, secret in fields.items():
            value = secret.get_secret_value()
            if (
                not HEADER_NAME.fullmatch(name)
                or name.lower() in HOP_HEADERS | {"host", "content-length", "expect"}
                or value.strip() != value
                or any(not 32 <= ord(char) <= 126 for char in value)
                or (info.field_name == "cookies" and any(char in value for char in ' ;,"\\'))
            ):
                raise ValueError("invalid header or cookie")
        if len({name.lower() for name in fields}) != len(fields):
            raise ValueError("duplicate header or cookie")
        return fields

    def request_headers(self) -> dict[str, str]:
        headers = {
            name.lower(): secret.get_secret_value() for name, secret in self.headers.items()
        }
        if self.cookies:
            cookies = [
                f"{name}={value.get_secret_value()}" for name, value in self.cookies.items()
            ]
            headers["cookie"] = "; ".join(filter(None, (headers.get("cookie"), *cookies)))
        return headers


class RenderRequest(Data):
    url: Url = Field(repr=False)
    wait_until: Literal["domcontentloaded", "load", "networkidle"] = "domcontentloaded"
    wait_for_selector: Selector | None = None
    extra_wait_ms: Annotated[int, Field(ge=0, le=5000)] = 0
    timeout_ms: Annotated[int, Field(ge=3000, le=25000)] = 15000
    actions: list[RenderAction] = Field(default_factory=list, max_length=8)
    capture_xhr: bool = False
    xhr_url_pattern: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = (
        None
    )
    accept_language: (
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9 .*,;=\-]{1,128}$")] | None
    ) = None
    credentials: Credentials = Field(default_factory=Credentials, repr=False)

    validate_selector = field_validator("wait_for_selector")(_selector)

    @field_validator("xhr_url_pattern")
    @classmethod
    def valid_pattern(cls, value):
        if value is not None:
            try:
                regex.compile(value, regex.VERSION0)
            except (regex.error, ValueError, OverflowError):
                raise ValueError("invalid URL filter") from None
        return value


class CapturedXHR(Data):
    url: Url
    body: str


class RenderResponse(Data):
    final_url: Url
    sensitive_url: bool = False
    status_code: int = Field(ge=100, le=599)
    html: str
    xhr: list[CapturedXHR] = Field(default_factory=list, max_length=MAX_XHR)
