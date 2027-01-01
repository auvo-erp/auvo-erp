import { useState } from "react";

import { Card, CardTitle, ErrorBox, Field, http, Input, query, useQuery } from "@auvo/core";

type Gruss = { text: string };

export function Gruss() {
  const [name, setName] = useState("Welt");
  const gruss = useQuery({
    queryKey: ["hallo", "gruss", name],
    queryFn: () => http.get<Gruss>(`/api/hallo/gruss${query({ name: name.trim() || undefined })}`),
  });

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Hallo</h1>
      <Card>
        <CardTitle title="Gruß vom Modul" sub="Beispiel für eine Modulseite: liest /api/hallo/gruss" />
        <Field label="Name">
          {(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} maxLength={50} />}
        </Field>
        <ErrorBox message={gruss.error?.message} />
        <p className="mb-0" role="status">
          {gruss.data?.text ?? "Lädt …"}
        </p>
      </Card>
    </div>
  );
}
