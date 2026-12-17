// Frappe loads app handlers after authentication. Keep doc_subscribe unchanged;
// doc_open joins the separate presence room, whose payload contains account emails.
const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000, 16000, 30000];

module.exports = function (socket) {
  // System-type Guests must not receive the Desk-wide list_update feed either.
  socket.leave("all");
  // Resolves to true or false when the server answers, and throws when it could not
  // answer (network error, 5xx or 429), so callers can tell "no" from "unknown".
  const canViewPresence = async () => {
    const response = await socket.frappe_request(
      "/api/method/gameplan.guest_payload.can_view_presence",
    );
    if (response.status >= 500 || response.status === 429) {
      throw new Error(`can_view_presence returned ${response.status}`);
    }
    if (!response.ok) return false;
    const { message } = await response.json();
    return message === true;
  };
  // Joins "all" only after the server says yes. While it cannot answer (a deploy or an
  // outage), keep asking at most every 30 seconds until it does or the socket closes:
  // a System User can also be a Guest, so an unanswered check must not admit anyone.
  const joinSiteRoom = async () => {
    if (socket.user_type !== "System User") return;
    for (let attempt = 0; !socket.disconnected; attempt++) {
      try {
        if (await canViewPresence()) socket.join("all");
        return;
      } catch {
        const delay =
          RETRY_DELAYS_MS[Math.min(attempt, RETRY_DELAYS_MS.length - 1)];
        await new Promise((resolve) => setTimeout(resolve, delay));
      }
    }
  };
  joinSiteRoom().catch(() => {});
  socket.use(async ([event], next) => {
    if (event !== "doc_open") return next();
    try {
      if (await canViewPresence()) return next();
    } catch {
      // A failed identity check must not admit the socket to the presence room.
    }
    next(new Error("Document presence is not available to Guests"));
  });
};
