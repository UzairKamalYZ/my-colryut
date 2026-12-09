import type { ReactNode } from "react";
import { AlertTriangle, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-bold md:text-3xl">{title}</h1>
        {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}

export function LoadingBlock({ rows = 3, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-live="polite" className="space-y-3">
      <span className="sr-only">{label}…</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-20 w-full rounded-xl" />
      ))}
    </div>
  );
}

export function ErrorBlock({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : "Something went wrong";
  return (
    <Card role="alert" className="border-danger/40">
      <CardContent className="flex flex-wrap items-center gap-3 p-4">
        <AlertTriangle aria-hidden="true" className="size-5 text-danger" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">Couldn't load this</p>
          <p className="text-sm text-muted-foreground">{msg}</p>
        </div>
        {onRetry ? (
          <Button variant="outline" size="sm" onClick={onRetry}>
            <RotateCw aria-hidden="true" /> Try again
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}

export function EmptyBlock({ children }: { children: ReactNode }) {
  return (
    <Card>
      <CardContent className="p-6 text-center text-sm text-muted-foreground">{children}</CardContent>
    </Card>
  );
}
