import { redirect } from "@tanstack/react-router"
import { AxiosError } from "axios"

import { type UserPublic, type UserRole, UsersService } from "@/client"

// The backend enforces access (app/api/deps.py); these helpers only make the
// UI reflect it.

export const ADMIN_OR_MANAGER: UserRole[] = ["admin", "manager"]

export const ROLES = [
  "admin",
  "manager",
  "member",
] as const satisfies readonly UserRole[]

export const ROLE_LABELS: Record<UserRole, string> = {
  admin: "Admin",
  manager: "Manager",
  member: "Member",
}

export class ForbiddenError extends Error {
  constructor() {
    super("Not authorized")
    this.name = "ForbiddenError"
  }
}

export const isForbidden = (error: unknown): boolean =>
  error instanceof ForbiddenError ||
  (error instanceof AxiosError && error.response?.status === 403)

export const hasRole = (
  user: UserPublic | null | undefined,
  roles: UserRole[],
): boolean => !!user?.role && roles.includes(user.role)

// For a route's beforeLoad. Covers direct URL navigation too, since it runs
// before the page renders. 401 -> login page; wrong role -> ForbiddenError,
// which the route's errorComponent shows as the Not authorized page.
export const requireRole = async (roles: UserRole[]): Promise<void> => {
  let user: UserPublic
  try {
    user = (await UsersService.readUserMe()).data
  } catch (error) {
    if (error instanceof AxiosError && error.response?.status === 401) {
      localStorage.removeItem("access_token")
      throw redirect({ to: "/login" })
    }
    throw error
  }
  if (!hasRole(user, roles)) {
    throw new ForbiddenError()
  }
}
