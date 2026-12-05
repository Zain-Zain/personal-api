// serves the static snapshot from publish.py, read only
export default {
  async fetch(request, env) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("This site is read-only", { status: 405 });
    }
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) {
      // history?days=30 -> history-30.json
      const days = url.searchParams.get("days");
      url.pathname += (days ? `-${encodeURIComponent(days)}` : "") + ".json";
      url.search = "";
    }
    return env.ASSETS.fetch(new Request(url, request));
  },
};
