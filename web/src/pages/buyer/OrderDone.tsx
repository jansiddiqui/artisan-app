import { Navigate, useLocation, useNavigate } from "react-router";
import { rupees, type Order } from "../../api";
import { useApp } from "../../state";
import { Button, Card } from "../../ui";

export default function OrderDone() {
  const { t } = useApp();
  const navigate = useNavigate();
  const state = useLocation().state as { order?: Order; title?: string } | null;
  const order = state?.order;
  if (!order) return <Navigate to="/shop" replace />;

  return (
    <div className="space-y-5 py-6 text-center" data-testid="order-done">
      <div className="text-7xl">✅</div>
      <h1 className="text-3xl font-bold">{t("done.title")}</h1>
      <Card className="space-y-1 text-lg">
        <p className="font-semibold">{state?.title}</p>
        <p>{t("done.summary", { qty: order.qty, price: rupees(order.unit_price), total: rupees(order.qty * order.unit_price) })}</p>
        <p className="text-sm text-stone-500">#{order.id.slice(0, 8)}</p>
      </Card>
      <p className="rounded-xl bg-amber-100 p-3 font-semibold text-amber-900">{t("done.demo")}</p>
      <Button onClick={() => navigate("/shop")}>{t("done.shop")}</Button>
    </div>
  );
}
