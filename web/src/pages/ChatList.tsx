import { useState } from "react";
import { Link } from "react-router";
import { api, type ConversationSummary } from "../api";
import { useApp } from "../state";
import { Card, ErrorBox, PageTitle, Spinner, Thumb, usePolling } from "../ui";

export default function ChatList() {
  const { t, user } = useApp();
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
    <div className="space-y-3">
      <PageTitle>{t("chats.title")}</PageTitle>
      <ErrorBox error={error} />
      {items === null && !error && <Spinner />}
      {items?.length === 0 && <p className="py-8 text-center text-lg text-stone-500">{t("chats.empty")}</p>}
      {items?.map((c) => (
        <Link key={c.id} to={`/chats/${c.id}`} data-testid="chat-row" className="block">
          <Card className="flex items-center gap-3">
            <Thumb src={c.image_url} className="h-14 w-14" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-lg font-semibold">{c.product_title}</p>
              <p className="text-sm text-stone-500">{t("chats.with", { name: c.other_name ?? "" })}</p>
              <p className="truncate text-stone-700">{c.last_message?.text}</p>
            </div>
            {c.pending_drafts > 0 && (
              <span className="rounded-full bg-red-600 px-2.5 py-0.5 text-sm font-bold text-white">{c.pending_drafts}</span>
            )}
          </Card>
        </Link>
      ))}
    </div>
  );
}
