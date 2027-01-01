import { useSearchParams } from "react-router";

import { Segmented } from "../../components/form";
import { CustomerTemplates } from "./CustomerTemplates";
import { MailAccounts } from "./MailAccounts";
import { MailOutbox } from "./MailOutbox";
import { MailTemplates } from "./MailTemplates";

type Tab = "konten" | "vorlagen" | "kundenvorlagen" | "postausgang";

export function MailSettings() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("ansicht") as Tab | null) ?? "konten";

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">E-Mail</h1>
        <p className="mt-1 mb-0 text-muted">
          Mailkonten je Zweck, Vorlagen und Postausgang. Gesendet wird im Hintergrund; Mails an Kunden werden 6 Jahre
          aufbewahrt, interne Mails 12 Monate.
        </p>
      </div>
      <Segmented<Tab>
        label="Ansicht"
        value={tab}
        onChange={(v) => setParams(v === "konten" ? {} : { ansicht: v }, { replace: true })}
        options={[
          { value: "konten", label: "Konten" },
          { value: "vorlagen", label: "Systemvorlagen" },
          { value: "kundenvorlagen", label: "Kundenvorlagen" },
          { value: "postausgang", label: "Postausgang" },
        ]}
      />
      {tab === "konten" && <MailAccounts />}
      {tab === "vorlagen" && <MailTemplates />}
      {tab === "kundenvorlagen" && <CustomerTemplates />}
      {tab === "postausgang" && <MailOutbox />}
    </div>
  );
}
