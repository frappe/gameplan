// Frappe loads app handlers after authentication. Keep doc_subscribe unchanged;
// doc_open joins the separate presence room, whose payload contains account emails.
const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000, 16000];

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
  const joinSiteRoom = async () => {
    if (socket.user_type !== "System User") return;
    for (let attempt = 0; ; attempt++) {
      try {
        if (await canViewPresence()) socket.join("all");
        return;
      } catch {
        if (attempt >= RETRY_DELAYS_MS.length) break;
        await new Promise((resolve) =>
          setTimeout(resolve, RETRY_DELAYS_MS[attempt]),
        );
        if (socket.disconnected) return;
      }
    }
    // The server could not answer (a deploy or an outage), so it could not say this is a
    // Guest. A Guest's check gets a definite "false" and never reaches this line; do not
    // leave a System User out of site-wide realtime for the rest of the connection.
    socket.join("all");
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
