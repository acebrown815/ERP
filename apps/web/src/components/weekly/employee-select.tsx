"use client";

import { useQuery } from "@tanstack/react-query";

import { Select } from "@/components/ui/input";
import { api } from "@/lib/api";
import type { WeeklyBrowse } from "@/lib/types";

/** Whose weekly reports the user can open (themselves first), and the weeks of one of them. */
export const browseQuery = (employeeId: string) => ({
  queryKey: ["weekly", "browse", employeeId],
  queryFn: () => api.get<WeeklyBrowse>("/work-reports/browse", { employee_id: employeeId }),
});

/** Switch to someone else whose reports they review; nothing for those who only see their own. */
export function EmployeeSelect({ employeeId, onPick, disabled }: { employeeId: string; onPick: (id: string) => void; disabled?: boolean }) {
  const b = useQuery(browseQuery(employeeId)).data;
  if (!b || b.people.length < 2) return null;
  return (
    <Select aria-label="Employee" className="h-9 w-auto min-w-48" value={employeeId} disabled={disabled} onChange={(e) => onPick(e.target.value)}>
      {b.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
    </Select>
  );
}
