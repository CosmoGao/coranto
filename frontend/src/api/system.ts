import { queryOptions } from "@tanstack/react-query";
import { api } from "./client";

export type BuildVersion = { version: string; commit: string };

export const versionKey = ["system", "version"] as const;
export const versionQuery = queryOptions({
  queryKey: versionKey,
  queryFn: ({ signal }) => api<BuildVersion>("/version", { signal }),
  retry: false,
  staleTime: Infinity,
});

const releaseTag = /^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$/;
const safeVersion = /^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/;
const commitSha = /^[0-9a-fA-F]{7,40}$/;

export function formatBuildVersion(info?: BuildVersion | null): string {
  const version = info?.version;
  if (typeof version !== "string") return "Coranto";
  if (releaseTag.test(version)) return `Coranto ${version}`;
  if (!safeVersion.test(version) || version.includes("..") || version.toLowerCase() === "unknown") {
    return "Coranto";
  }
  const commit = info?.commit;
  if (typeof commit === "string" && commitSha.test(commit)) {
    return `Coranto ${version} ${commit.slice(0, 7).toLowerCase()}`;
  }
  return `Coranto ${version}`;
}
