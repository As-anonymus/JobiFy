export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** FastAPI `detail` is a string (our rules) or a list of `{loc, msg}` (pydantic 422). */
export function detailMessage(detail: unknown): string | undefined {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return undefined;
  const parts = detail
    .map((d) => {
      if (typeof d?.msg !== "string") return null;
      const loc = Array.isArray(d.loc) ? d.loc.filter((l: unknown) => l !== "body").join(".") : "";
      return loc ? `${loc}: ${d.msg}` : d.msg;
    })
    .filter((m): m is string => m !== null);
  return parts.length ? parts.join("; ") : undefined;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    credentials: "include",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) {
    window.location.assign("/auth/login");
    throw new ApiError(401, "Not signed in");
  }
  if (!res.ok) {
    let message = res.statusText;
    try {
      const data = await res.json();
      message = detailMessage(data?.detail) ?? message;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, message || `HTTP ${res.status}`);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const apiGet = <T>(path: string): Promise<T> => request<T>("GET", path);
export const apiSend = <T>(method: string, path: string, body?: unknown): Promise<T> =>
  request<T>(method, path, body);
