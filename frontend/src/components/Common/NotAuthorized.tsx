import type { ErrorComponentProps } from "@tanstack/react-router"
import { Link } from "@tanstack/react-router"

import ErrorComponent from "@/components/Common/ErrorComponent"
import { Button } from "@/components/ui/button"
import { isForbidden } from "@/lib/roles"

// Same layout as NotFound, but rendered inside the app layout (sidebar stays),
// so it uses a smaller min-height than the full-screen pages.
const NotAuthorized = () => {
  return (
    <div
      className="flex min-h-[60vh] items-center justify-center flex-col p-4"
      data-testid="not-authorized"
    >
      <div className="flex items-center z-10">
        <div className="flex flex-col ml-4 items-center justify-center p-4">
          <span className="text-6xl md:text-8xl font-bold leading-none mb-4">
            403
          </span>
          <span className="text-2xl font-bold mb-2">Not authorized</span>
        </div>
      </div>

      <p className="text-lg text-muted-foreground mb-4 text-center z-10">
        You don't have permission to view this page.
      </p>
      <div className="z-10">
        <Link to="/">
          <Button className="mt-4">Go Home</Button>
        </Link>
      </div>
    </div>
  )
}

// errorComponent for role-guarded routes: 403 -> Not authorized, else the
// generic error page.
export const RoleGuardError = ({ error }: ErrorComponentProps) =>
  isForbidden(error) ? <NotAuthorized /> : <ErrorComponent />

export default NotAuthorized
