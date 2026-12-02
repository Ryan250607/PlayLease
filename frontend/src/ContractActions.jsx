import {
  Collapsible,
  CollapsibleTrigger,
  CollapsibleContent,
} from "./components/ui/collapsible";
import { Button } from "./components/ui/button";

export function ActionBar({ children }) {
  return <div className="contract-actions">{children}</div>;
}
export function Action({
  children,
  secondary = false,
  type = "button",
  ...props
}) {
  return (
    <Button
      variant={secondary ? "secondary" : "default"}
      type={type}
      {...props}
    >
      {children}
    </Button>
  );
}

export function LeaseActions({ rental: r, open, handoff }) {
  if (!["pending", "active"].includes(r.status)) return null;
  const draft = () =>
    r.contract_draft
      ? open("review", { r, id: r.contract_draft.id })
      : open("draft", { r });
  const draftLabel = r.contract_draft
    ? "继续签约"
    : r.contracts.length
      ? "新合同"
      : "签合同";
  const draftClass =
    !r.contract_draft && r.contracts.length > 0 ? "new-contract" : undefined;
  const current = r.contracts.find((c) => c.lease_version === r.version - 1);
  return (
    <ActionBar>
      {r.status === "active" ? (
        <>
          <Action onClick={() => open("return", { r })}>登记归还</Action>
          <Action secondary onClick={() => open("renew", { r })}>
            续租
          </Action>
        </>
      ) : r.ready_to_deliver && current ? (
        <>
          <Action onClick={() => open("deliver", { r })}>确认收款并交付</Action>
          <Action secondary onClick={() => handoff(current.id)}>
            付款页
          </Action>
        </>
      ) : (
        <Action className={draftClass} onClick={draft}>
          {draftLabel}
        </Action>
      )}
      <Collapsible className="more-actions">
        <CollapsibleTrigger asChild>
          <Button variant="ghost">更多</Button>
        </CollapsibleTrigger>
        <CollapsibleContent>
          {(r.status === "active" || r.ready_to_deliver) && (
            <Button className={draftClass} onClick={draft}>
              {draftLabel}
            </Button>
          )}
          <Button onClick={() => open("lease", { r })}>编辑</Button>
          {r.status === "pending" && (
            <Button onClick={() => open("cancel", { r })}>取消交付</Button>
          )}
        </CollapsibleContent>
      </Collapsible>
    </ActionBar>
  );
}
