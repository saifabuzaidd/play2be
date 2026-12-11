/* Central /api/v1 client: Bearer token storage, JSON helpers, uniform Arabic error handling. */
(function () {
  "use strict";
  const BASE = "/api/v1";
  const KEY = "p2b_session";

  const session = {
    get() { try { return JSON.parse(sessionStorage.getItem(KEY)) || null; } catch (e) { return null; } },
    set(role, token, extra) { sessionStorage.setItem(KEY, JSON.stringify({ role, token, extra: extra || {} })); },
    clear() { sessionStorage.removeItem(KEY); },
  };

  class ApiError extends Error {
    constructor(status, detail) { super(ApiError.format(status, detail)); this.status = status; this.detail = detail; }
    static format(status, detail) {
      if (detail && typeof detail === "object" && !Array.isArray(detail)) return detail.message_ar || detail.message || JSON.stringify(detail);
      if (Array.isArray(detail)) return detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
      return detail || ("HTTP " + status);
    }
  }

  async function request(method, path, body, opts) {
    const s = session.get();
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (s && s.token && !(opts && opts.anonymous)) headers.Authorization = "Bearer " + s.token;
    let res;
    try {
      res = await fetch(BASE + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (e) {
      throw new ApiError(0, "تعذر الاتصال بالخادم، تحقق من الشبكة.");
    }
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (res.status === 401 && s) { session.clear(); window.dispatchEvent(new Event("p2b-unauthorized")); }
    if (!res.ok) throw new ApiError(res.status, data && data.detail !== undefined ? data.detail : null);
    return data;
  }

  window.P2B = {
    session, ApiError, roles: {},
    api: {
      get: (p) => request("GET", p),
      post: (p, b) => request("POST", p, b === undefined ? {} : b),
      put: (p, b) => request("PUT", p, b),
      patch: (p, b) => request("PATCH", p, b),
      del: (p) => request("DELETE", p),
      anon: { get: (p) => request("GET", p, undefined, { anonymous: true }), post: (p, b) => request("POST", p, b, { anonymous: true }) },
    },
  };
})();
