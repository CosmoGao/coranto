export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: Record<string, string> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type RequestOptions = {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: object;
  signal?: AbortSignal;
};

export async function api<T>(path: string, { method = "GET", body, signal }: RequestOptions = {}): Promise<T> {
  const multipart = body instanceof FormData;
  const response = await fetch(`/api/v1${path}`, {
    method,
    credentials: "same-origin",
    headers: body && !multipart ? { "Content-Type": "application/json" } : undefined,
    body: multipart ? body : body ? JSON.stringify(body) : undefined,
    signal,
  });
  await requireOk(response);
  if (response.status === 204) return undefined as T;
  return response.json();
}

export async function requireOk(response: Response) {
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      data?.error?.code ?? "REQUEST_ERROR",
      data?.error?.message ?? "服务暂不可用，请稍后重试。",
      data?.error?.details?.fields,
    );
  }
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : "无法连接到邸报，请检查网络后重试。";
}
