import { Suspense } from "react";
import Workbench from "@/components/workbench";
export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="boot-screen">
          Repo Intelligence<span>…</span>
        </div>
      }
    >
      <Workbench />
    </Suspense>
  );
}
