import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { api, type ConversationSummary, type MessageView } from "../api";
import type { Key } from "../i18n";
import { useApp } from "../state";
import { ErrorBox, PageTitle, Spinner, Thumb, usePolling } from "../ui";

const CHIPS: Key[] = ["chat.chip_price", "chat.chip_bulk", "chat.chip_delivery"];

/** Chat for both roles. Buyer: own messages + sent replies, can write. Seller: read-only view
 *  (replies are approved in the inbox). Polls every 3 s (buyer) / 5 s (seller). */
export default function ChatPage() {
  const { id } = useParams();
  const { t, user } = useApp();
  const role = user!.role;
  const [conv, setConv] = useState<ConversationSummary | null>(null);
  const [messages, setMessages] = useState<MessageView[] | null>(null);
  const [outbox, setOutbox] = useState<string | null>(null);  // optimistic message being sent
  const [text, setText] = useState("");
  const [error, setError] = useState<unknown>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.conversations(user!.id).then((all) => setConv(all.find((c) => c.id === id) ?? null)).catch(setError);
  }, [user, id]);

  const refresh = async () => {
    try {
      setMessages(await api.messages(id!, role));
    } catch (e) {
      setError(e);
    }
  };
  usePolling(refresh, role === "buyer" ? 3000 : 5000, [id, role]);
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
    <div className="flex min-h-[calc(100dvh-10rem)] flex-col">
      <PageTitle back>{conv?.other_name ?? t("chats.title")}</PageTitle>
      {conv && (
        <div className="mb-3 flex items-center gap-3 rounded-2xl bg-white p-2 ring-1 ring-stone-200" data-testid="chat-product">
          <Thumb src={conv.image_url} className="h-12 w-12" />
          <p className="min-w-0 flex-1 truncate font-semibold">{conv.product_title}</p>
          {role === "buyer" && (
            <Link to={`/buy/${conv.product_id}`} className="rounded-xl bg-clay-600 px-3 py-2 font-semibold text-white">
              {t("chat.buy")}
            </Link>
          )}
        </div>
      )}

      <div className="flex-1 space-y-2" data-testid="messages">
        {messages === null && !error && <Spinner />}
        {visible.map((m) => <Bubble key={m.id} m={m} mine={m.sender === role} />)}
        {outbox && (
          <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-clay-600/70 px-4 py-2 text-lg text-white">
            {outbox}
            <p className="text-right text-xs opacity-80">{t("chat.sending")}</p>
          </div>
        )}
        {waiting && (
          <p className="flex items-center gap-2 py-2 text-stone-500" data-testid="waiting">
            <span className="inline-flex gap-1">
              {[0, 1, 2].map((i) => (
                <span key={i} className="h-2 w-2 animate-bounce rounded-full bg-stone-400" style={{ animationDelay: `${i * 150}ms` }} />
              ))}
            </span>
            {t("chat.waiting")}
          </p>
        )}
        {pendingDraft && (
          <Link to="/seller/inbox" className="block rounded-xl bg-amber-100 p-3 font-semibold text-amber-900">
            📥 {t("chat.draft_waiting")} → {t("chat.open_inbox")}
          </Link>
        )}
        <div ref={bottom} />
      </div>

      <ErrorBox error={error} />

      {role === "buyer" && (
        <div className="sticky bottom-20 mt-3 space-y-2 bg-cream pt-2">
          <div className="flex gap-2 overflow-x-auto pb-1">
            {CHIPS.map((k) => (
              <button key={k} disabled={!!outbox} onClick={() => send(t(k))}
                className="min-h-11 shrink-0 rounded-full border-2 border-clay-200 bg-white px-3 font-semibold text-clay-700 disabled:opacity-50">
                {t(k)}
              </button>
            ))}
          </div>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void send(text); }}>
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder={t("chat.placeholder")}
              data-testid="chat-input" maxLength={2000}
              className="min-h-12 flex-1 rounded-2xl border-2 border-stone-200 bg-white px-4 text-lg outline-none focus:border-clay-500" />
            <button type="submit" disabled={!text.trim() || !!outbox} data-testid="chat-send"
              className="min-h-12 rounded-2xl bg-clay-600 px-5 text-lg font-bold text-white disabled:bg-clay-300">
              {t("chat.send")}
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
      className={`max-w-[85%] rounded-2xl px-4 py-2 text-lg ${mine
        ? "ml-auto rounded-br-sm bg-clay-600 text-white"
        : "mr-auto rounded-bl-sm bg-white ring-1 ring-stone-200"}`}>
      <p className="whitespace-pre-wrap">{m.text}</p>
      {showOriginal && <p className="mt-1 text-sm text-stone-500">{t("inbox.original")}: {m.original_text}</p>}
      <p className={`text-right text-xs ${mine ? "text-white/70" : "text-stone-400"}`}>
        {new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
      </p>
    </div>
  );
}
