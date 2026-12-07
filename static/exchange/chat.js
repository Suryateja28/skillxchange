(() => {
  const messageList = document.getElementById("chat-message-list");
  if (!messageList) {
    return;
  }

  const unreadBadge = document.getElementById("chat-unread-badge");
  const currentUserId = Number(messageList.dataset.currentUserId);
  let lastMessageId = Number(messageList.dataset.afterId || 0);
  let isPolling = false;

  function appendMessage(message) {
    const emptyState = messageList.querySelector(".chat-empty");
    if (emptyState) {
      emptyState.remove();
    }

    const shouldScroll =
      messageList.scrollHeight - messageList.scrollTop - messageList.clientHeight < 60;
    const article = document.createElement("article");
    article.className = "chat-message";
    if (message.sender_id === currentUserId) {
      article.classList.add("chat-message-own");
    }

    const author = document.createElement("span");
    author.className = "chat-message-author";
    author.textContent = `${message.sender_name} · ${message.created_at}`;
    article.append(author);

    if (message.text) {
      const text = document.createElement("p");
      text.className = "chat-message-text";
      text.textContent = message.text;
      article.append(text);
    }

    if (message.attachment_url) {
      const link = document.createElement("a");
      link.className = "chat-attachment";
      link.href = message.attachment_url;
      const icon = document.createElement("span");
      icon.className = "attachment-icon";
      icon.textContent = "↓";
      const details = document.createElement("span");
      const name = document.createElement("strong");
      name.textContent = message.attachment_name;
      const label = document.createElement("small");
      label.textContent = "Download attachment";
      details.append(name, label);
      link.append(icon, details);
      article.append(link);
    }

    messageList.append(article);
    if (shouldScroll) {
      messageList.scrollTop = messageList.scrollHeight;
    }
  }

  function updateUnreadBadge(count) {
    if (!unreadBadge) {
      return;
    }
    unreadBadge.textContent = String(count);
    unreadBadge.setAttribute("aria-label", `${count} unread messages`);
    unreadBadge.hidden = count === 0;
  }

  async function pollMessages() {
    if (isPolling || document.visibilityState !== "visible") {
      return;
    }
    isPolling = true;
    try {
      const response = await fetch(
        `${messageList.dataset.updatesUrl}?after=${lastMessageId}`,
        { credentials: "same-origin", cache: "no-store" }
      );
      const contentType = response.headers.get("content-type") || "";
      if (!response.ok || !contentType.includes("application/json")) {
        return;
      }

      const data = await response.json();
      data.messages.forEach(appendMessage);
      lastMessageId = Math.max(lastMessageId, data.last_id);
      updateUnreadBadge(data.unread_count);
    } catch (error) {
      console.error("Could not refresh chat messages.", error);
    } finally {
      isPolling = false;
    }
  }

  window.setInterval(pollMessages, 5000);
})();
