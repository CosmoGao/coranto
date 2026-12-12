// 限制 npm 的传递依赖下载。--registry 本身不会阻止元数据中的外部 tarball URL。
const http = require("node:http");
const https = require("node:https");
const { createRequire } = require("node:module");
const npmRequire = createRequire("/opt/cli/npm/package.json");
const pacote = npmRequire("pacote");
const packageArg = npmRequire("npm-package-arg");
const registry = new URL(process.env.npm_config_registry);
const packagePath = /^\/(?:@[\w.-]+\/)?[\w.-]+(?:\/-\/[\w.+-]+\.tgz)?$/;
// npm 也支持本地目录、Git 和缺失 SHA-512 的旧包。仅接受带完整性的注册表依赖。
const manifest = pacote.manifest;
pacote.manifest = async function (spec, options) {
  const parsed = packageArg(spec);
  if (!parsed.registry) throw new Error("仅支持注册表中的包");
  const data = await manifest(spec, options);
  if (!/^sha512-[A-Za-z0-9+/]{86}==$/.test(data.dist?.integrity)) {
    throw Object.assign(new Error("缺少包完整性"), { code: "EINTEGRITY" });
  }
  const tarball = new URL(data.dist.tarball);
  if (tarball.origin !== registry.origin || !packagePath.test(tarball.pathname) ||
      tarball.username || tarball.password || tarball.search || tarball.hash) {
    throw new Error("不支持的包归档地址");
  }
  return data;
};
for (const transport of [http, https]) {
  const request = transport.request;
  transport.request = function (options, ...rest) {
    const port = options.port || (options.protocol === "https:" ? "443" : "80");
    const origin = new URL(options.protocol + "//" + options.hostname + ":" + port);
    if (origin.origin !== registry.origin || options.method !== "GET" ||
        !packagePath.test(decodeURIComponent(options.path))) {
      throw new Error("不支持的 npm 下载地址");
    }
    const req = request.call(transport, options, ...rest);
    req.prependListener("response", response => {
      let size = 0;
      if (response.statusCode >= 300 && response.statusCode < 400) {
        response.destroy(new Error("不支持重定向"));
      }
      response.on("data", chunk => {
        size += chunk.length;
        if (size > 512 * 1024 * 1024) response.destroy(new Error("下载超过限制"));
      });
    });
    return req;
  };
}
