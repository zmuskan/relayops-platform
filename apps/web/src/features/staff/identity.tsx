import { createContext, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { useStaff } from "../../api/queries";
import type { StaffMember } from "../../api/types";

interface Identity {
  staff: StaffMember[];
  current: StaffMember | undefined;
  choose: (id: number | undefined) => void;
  failed: boolean;
}

const IdentityContext = createContext<Identity | null>(null);

/**
 * Who the person at the screen says they are. A demo shortcut: there is no login, and the
 * choice lasts until the page is reloaded, so nobody acts under a name left over from before.
 */
export function IdentityProvider({ children }: { children: ReactNode }) {
  const { data, isError } = useStaff();
  const [id, choose] = useState<number>();
  const value = useMemo(() => {
    const staff = data?.staff ?? [];
    return { staff, current: staff.find((s) => s.id === id), choose, failed: isError };
  }, [data, id, isError]);
  return <IdentityContext value={value}>{children}</IdentityContext>;
}

export function useIdentity(): Identity {
  const identity = useContext(IdentityContext);
  if (!identity) throw new Error("IdentityProvider is missing");
  return identity;
}

export function StaffPicker({ id, label }: { id: string; label: string }) {
  const { staff, current, choose, failed } = useIdentity();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={current?.id ?? ""}
        onChange={(event) => {
          choose(event.target.value === "" ? undefined : Number(event.target.value));
        }}
      >
        <option value="">{failed ? "Staff list not available" : "Choose a person"}</option>
        {staff.map((s) => (
          <option key={s.id} value={s.id}>
            {s.full_name} ({s.role})
          </option>
        ))}
      </select>
    </div>
  );
}
