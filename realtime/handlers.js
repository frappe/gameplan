// Frappe loads app handlers after authentication; block presence rooms and site-wide feed for Guests.
const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000, 16000, 30000];

module.exports = function (socket) {
  socket.leave("all");
  const canViewPresence = async () => {
    const response = await socket.frappe_request(
      "/api/method/gameplan.public_payload.can_view_presence",
    );
    if (response.status >= 500 || response.status === 429) {
      throw new Error(`can_view_presence returned ${response.status}`);
    }
    return response.ok && (await response.json()).message === true;
  };
  const joinSiteRoom = async () => {
    if (socket.user_type !== "System User") return;
    for (let attempt = 0; !socket.disconnected; attempt++) {
      try {
        if (await canViewPresence()) socket.join("all");
        return;
      } catch {
        const delay = RETRY_DELAYS_MS[Math.min(attempt, RETRY_DELAYS_MS.length - 1)];
        await new Promise((resolve) => setTimeout(resolve, delay));
      }
    }
  };
  joinSiteRoom().catch(() => {});
  socket.use(async ([event], next) => {
    if (event !== "doc_open") return next();
    try {
      if (await canViewPresence()) return next();
    } catch {}
    next(new Error("Document presence is not available to Guests"));
  });
};
