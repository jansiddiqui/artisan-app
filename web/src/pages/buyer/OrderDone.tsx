import { Check, Info } from "lucide-react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { rupees, type Order } from "../../api";
import { useApp } from "../../state";
import { Button, Card, Heading } from "../../ui";

export default function OrderDone() {
  const { t } = useApp();
  const navigate = useNavigate();
  const state = useLocation().state as { order?: Order; title?: string } | null;
  const order = state?.order;
  if (!order) return <Navigate to="/shop" replace />;

  return (
    <div className="rise flex flex-col items-center pt-8 text-center" data-testid="order-done">
      <span className="flex h-24 w-24 items-center justify-center rounded-full bg-ok-50 ring-8 ring-ok-50/60">
        <span className="flex h-16 w-16 items-center justify-center rounded-full bg-ok-700 text-white">
          <Check className="h-9 w-9" aria-hidden />
        </span>
      </span>
      <Heading title={t("done.title")} sub={t("done.sub")} className="mt-6 text-center" />

      <Card className="mt-6 w-full text-left">
        <p className="text-base font-medium">{state?.title}</p>
        <div className="mt-3 flex items-end justify-between">
          <p className="text-[15px] text-muted">{order.qty} × {rupees(order.unit_price)}</p>
          <p className="text-[28px] font-light leading-none text-clay-600">{rupees(order.qty * order.unit_price)}</p>
        </div>
        <p className="mt-3 text-[13px] text-muted">#{order.id.slice(0, 8)}</p>
      </Card>

      <p className="mt-4 inline-flex items-center gap-2 rounded-full bg-warn-50 px-4 py-2 text-[15px] font-medium text-warn-800 ring-1 ring-warn-200">
        <Info className="h-4 w-4" aria-hidden /> {t("done.demo")}
      </p>
      <div className="mt-6 w-full">
        <Button onClick={() => navigate("/shop")}>{t("done.shop")}</Button>
      </div>
    </div>
  );
}
