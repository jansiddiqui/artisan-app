import { useEffect, useRef, useState } from "react";
import { Inbox, SendHorizontal } from "lucide-react";
import { Link, useParams } from "react-router";
import { api, type MessageView } from "../api";
import type { Key } from "../i18n";
import { POLL, refreshPolled, usePolled } from "../polling";
import { useApp } from "../state";
import { ErrorBox, Thumb } from "../ui";

const CHIPS: Key[] = ["chat.chip_price", "chat.chip_bulk", "chat.chip_delivery"];

/** Chat for both roles. Buyer: own messages + sent replies, can write. Seller: read-only view
 *  (replies are approved in the inbox). Messages poll every 3 s only while a chat is open. */
export default function ChatPage() {
  const { id } = useParams();
  const { t, user } = useApp();
  const role = user!.role;
  const convQ = usePolled(POLL.conversations(user!.id), () => api.conversations(user!.id), POLL.list);
  const conv = convQ.data?.find((c) => c.id === id) ?? null;
  const messagesQ = usePolled(POLL.messages(id!, role), () => api.messages(id!, role), POLL.chat);
  const messages: MessageView[] | null = messagesQ.loaded ? messagesQ.data ?? null : null;
  const [outbox, setOutbox] = useState<string | null>(null);  // optimistic message being sent
  const [text, setText] = useState("");
  const [sendError, setSendError] = useState<unknown>(null);
  const error = sendError ?? (!messagesQ.data ? messagesQ.error : null);
  const bottom = useRef<HTMLDivElement>(null);
  const refresh = () => messagesQ.refresh();
  const setError = setSendError;
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [messages?.length, outbox]);

  async function send(body: string) {
    const msg = body.trim();
    if (!msg || outbox) return;
    setOutbox(msg);
    setText("");
    setError(null);
    try {
      await api.sendMessage(id!, msg);  // waits while the AI drafts a reply for the seller
      await refresh();
      void refreshPolled(POLL.conversations(user!.id));
    } catch (e) {
      setError(e);
      setText(msg);
      await refresh();
    } finally {
      setOutbox(null);
    }
  }

  const visible = messages?.filter((m) => m.status !== "draft_pending") ?? [];
  const pendingDraft = role === "seller" && messages?.some((m) => m.status === "draft_pending");
  const last = visible[visible.length - 1];
  const waiting = role === "buyer" && !outbox && last?.sender === "buyer";

  return (
    // The buyer's chips + input bar are 3.5rem taller than a normal action bar.
    <div className={`flex min-h-[calc(100dvh-6rem)] flex-col ${role === "buyer" ? "pb-14" : ""}`}>
      <h1 className="heading text-[26px] font-light leading-tight">{conv?.other_name ?? t("chats.title")}</h1>
      {conv && (
        <div className="mt-3 flex items-center gap-3 rounded-full bg-white p-1.5 pr-2 shadow-soft" data-testid="chat-product">
          <Thumb src={conv.image_url} className="h-10 w-10 rounded-full" />
          <p className="min-w-0 flex-1 truncate text-[15px] font-medium">{conv.product_title}</p>
          {role === "buyer" && (
            <Link to={`/buy/${conv.product_id}`} className="inline-flex min-h-11 items-center rounded-full bg-ink px-4 text-[15px] font-medium text-white">
              {t("chat.buy")}
            </Link>
          )}
        </div>
      )}

      <div className="mt-5 flex-1 space-y-2.5" data-testid="messages" aria-live="polite">
        {messages === null && !error && (
          <div className="space-y-2.5" aria-hidden>
            <div className="skeleton ml-auto h-11 w-3/5 rounded-3xl" />
            <div className="skeleton h-16 w-4/5 rounded-3xl" />
          </div>
        )}
        {messages !== null && visible.length === 0 && !outbox && (
          <p className="py-8 text-center text-[15px] text-muted">{t("chat.empty")}</p>
        )}
        {visible.map((m) => <Bubble key={m.id} m={m} mine={m.sender === role} />)}
        {outbox && (
          <div className="ml-auto max-w-[85%] rounded-3xl rounded-br-lg bg-ink/75 px-4 py-2.5 text-base text-white">
            {outbox}
            <p className="text-right text-[12px] text-white/80">{t("chat.sending")}</p>
          </div>
        )}
        {waiting && (
          <div className="flex items-center gap-3 pt-1" data-testid="waiting">
            <span className="inline-flex items-center gap-1 rounded-3xl rounded-bl-lg bg-white px-4 py-3.5 shadow-soft">
              {[0, 1, 2].map((i) => (
                <span key={i} className="h-2 w-2 animate-bounce rounded-full bg-stone-400" style={{ animationDelay: `${i * 150}ms` }} />
              ))}
            </span>
            <span className="text-[15px] text-muted">{t("chat.waiting")}</span>
          </div>
        )}
        {pendingDraft && (
          <Link to="/seller/inbox" className="flex items-center gap-2 rounded-card bg-warn-50 p-3.5 text-[15px] font-medium text-warn-800 ring-1 ring-warn-200">
            <Inbox className="h-5 w-5 shrink-0" aria-hidden /> {t("chat.draft_waiting")} · {t("chat.open_inbox")}
          </Link>
        )}
        <div ref={bottom} />
      </div>

      <ErrorBox error={error} />

      {role === "buyer" && (
        <div className="fixed inset-x-0 bottom-0 z-20 mx-auto max-w-[480px] space-y-2 px-4 pb-[var(--bar-offset)]" data-testid="action-bar">
          <div className="no-scrollbar -mx-4 flex gap-2 overflow-x-auto px-4 py-1">
            {CHIPS.map((k) => (
              <button key={k} disabled={!!outbox} onClick={() => send(t(k))}
                className="min-h-11 shrink-0 rounded-full bg-white/90 px-4 text-[15px] font-medium text-ink shadow-soft ring-1 ring-line disabled:opacity-50">
                {t(k)}
              </button>
            ))}
          </div>
          <form className="glass flex items-center gap-2 rounded-full p-1.5 pl-4" onSubmit={(e) => { e.preventDefault(); void send(text); }}>
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder={t("chat.placeholder")}
              aria-label={t("chat.placeholder")} data-testid="chat-input" maxLength={2000}
              className="min-h-11 min-w-0 flex-1 bg-transparent text-base text-ink placeholder:text-muted outline-none" />
            <button type="submit" disabled={!text.trim() || !!outbox} data-testid="chat-send" aria-label={t("chat.send")}
              className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-ink text-white transition disabled:bg-stone-300">
              <SendHorizontal className="h-5 w-5" aria-hidden />
            </button>
          </form>
        </div>
      )}
    </div>
  );
}

function Bubble({ m, mine }: { m: MessageView; mine: boolean }) {
  const { t } = useApp();
  const showOriginal = !mine && m.original_text && m.original_text !== m.text;
  return (
    <div data-testid={`msg-${m.sender}`}
      className={`rise max-w-[85%] px-4 py-2.5 text-base leading-relaxed ${mine
        ? "ml-auto rounded-3xl rounded-br-lg bg-ink text-white"
        : "mr-auto rounded-3xl rounded-bl-lg bg-white text-ink shadow-soft"}`}>
      <p className="whitespace-pre-wrap">{m.text}</p>
      {showOriginal && <p className="mt-1 text-sm text-muted">{t("inbox.original")}: {m.original_text}</p>}
      <p className={`mt-0.5 text-right text-[12px] ${mine ? "text-white/70" : "text-muted"}`}>
        {new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
      </p>
    </div>
  );
}
