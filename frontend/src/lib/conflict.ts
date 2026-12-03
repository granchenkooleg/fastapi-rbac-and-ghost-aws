import { AxiosError } from "axios"

// Must match VERSION_CONFLICT in backend/app/api/routes/users.py.
export const VERSION_CONFLICT = "This user was changed by someone else. Reload."

// True for the 409 a save gets when the user changed after the form loaded.
// Other 409s (such as "email already exists") are not version conflicts.
export const isVersionConflict = (err: Error) =>
  err instanceof AxiosError &&
  err.response?.status === 409 &&
  (err.response.data as { detail?: unknown })?.detail === VERSION_CONFLICT
