import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { Suspense } from "react"

import { MetricsService } from "@/client"
import { RoleGuardError } from "@/components/Common/NotAuthorized"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { ADMIN_OR_MANAGER, requireRole } from "@/lib/roles"

function getMetricsQueryOptions() {
  return {
    queryFn: async () => (await MetricsService.readMetrics()).data,
    queryKey: ["metrics"],
  }
}

export const Route = createFileRoute("/_layout/metrics")({
  component: Metrics,
  // Admin and Manager only (the backend /metrics/ router has the same guard).
  beforeLoad: () => requireRole(ADMIN_OR_MANAGER),
  errorComponent: RoleGuardError,
  head: () => ({
    meta: [
      {
        title: "Metrics - FastAPI Template",
      },
    ],
  }),
})

function MetricCard({ title, value }: { title: string; value: number }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground">
          {title}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <span className="text-3xl font-bold">{value}</span>
      </CardContent>
    </Card>
  )
}

function MetricsContent() {
  const { data: metrics } = useSuspenseQuery(getMetricsQueryOptions())
  const byRole = metrics.users_by_role

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
      <MetricCard title="Total users" value={metrics.total_users} />
      <MetricCard title="Active users" value={metrics.active_users} />
      <MetricCard title="Admins" value={byRole.admin ?? 0} />
      <MetricCard title="Managers" value={byRole.manager ?? 0} />
      <MetricCard title="Members" value={byRole.member ?? 0} />
    </div>
  )
}

function PendingMetrics() {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
      {Array.from({ length: 5 }, (_, i) => (
        <Skeleton key={i} className="h-28 rounded-xl" />
      ))}
    </div>
  )
}

function Metrics() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Metrics</h1>
        <p className="text-muted-foreground">Simple user metrics</p>
      </div>
      <Suspense fallback={<PendingMetrics />}>
        <MetricsContent />
      </Suspense>
    </div>
  )
}
