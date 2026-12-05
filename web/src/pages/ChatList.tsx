import { useState } from "react";
import { MessageCircle } from "lucide-react";
import { Link } from "react-router";
import { api, type ConversationSummary } from "../api";
import { useApp } from "../state";
import { EmptyState, ErrorBox, Heading, SkeletonList, Thumb, timeAgo, usePolling } from "../ui";

export default function ChatList() {
  const { t, user, lang } = useApp();
  const [items, setItems] = useState<ConversationSummary[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  usePolling(async () => {
    try {
      setItems(await api.conversations(user!.id));
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, 5000, [user?.id]);

  return (
    <div className="rise">
      <Heading title={t("chats.title")} sub={t("chats.sub")} />
      <div className="mt-6">
        <ErrorBox error={error} />
        {items === null && !error && <SkeletonList rows={3} />}
        {items?.length === 0 && <EmptyState icon={<MessageCircle className="h-6 w-6" aria-hidden />} text={t("chats.empty")} />}
        {!!items?.length && (
          <ul className="overflow-hidden rounded-card bg-white shadow-soft">
            {items.map((c, i) => (
              <li key={c.id} className={i ? "border-t border-line" : ""}>
                <Link to={`/chats/${c.id}`} data-testid="chat-row" className="flex items-center gap-3 px-4 py-3.5 transition hover:bg-stone-50">
                  <Thumb src={c.image_url} className="h-12 w-12" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline justify-between gap-2">
                      <p className="truncate text-base font-medium">{c.other_name}</p>
                      {c.last_message && <span className="shrink-0 text-[12px] text-muted">{timeAgo(c.last_message.created_at, lang)}</span>}
                    </div>
                    <p className="truncate text-[13px] text-muted">{c.product_title}</p>
                    <p className="truncate text-[15px] text-ink">{c.last_message?.text}</p>
                  </div>
                  {c.pending_drafts > 0 && (
                    <span className="min-w-6 rounded-full bg-clay-600 px-2 py-0.5 text-center text-[13px] font-semibold text-white">{c.pending_drafts}</span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
