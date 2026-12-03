import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Pencil } from "lucide-react"
import { useRef, useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import { type UserAdminUpdate, type UserPublic, UsersService } from "@/client"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import useCustomToast from "@/hooks/useCustomToast"
import { isVersionConflict, VERSION_CONFLICT } from "@/lib/conflict"
import { ROLE_LABELS, ROLES } from "@/lib/roles"
import { handleError } from "@/utils"

const formSchema = z
  .object({
    email: z.email({ message: "Invalid email address" }),
    full_name: z.string().optional(),
    password: z
      .string()
      .min(8, { message: "Password must be at least 8 characters" })
      .optional()
      .or(z.literal("")),
    confirm_password: z.string().optional(),
    role: z.enum(ROLES),
    is_active: z.boolean().optional(),
  })
  .refine((data) => !data.password || data.password === data.confirm_password, {
    message: "The passwords don't match",
    path: ["confirm_password"],
  })

type FormData = z.infer<typeof formSchema>

const toFormValues = (user: UserPublic): FormData => ({
  email: user.email,
  full_name: user.full_name ?? undefined,
  role: user.role ?? "member",
  is_active: user.is_active,
})

interface EditUserProps {
  user: UserPublic
  onSuccess: () => void
}

const EditUser = ({ user, onSuccess }: EditUserProps) => {
  const [isOpen, setIsOpen] = useState(false)
  const [conflict, setConflict] = useState(false)
  // The versions the form was loaded from. Captured when the form is loaded,
  // not read from `user` at submit: a background refetch of the users list
  // would otherwise swap in the newer versions and hide the conflict.
  // access_version guards role and active status; profile_version guards
  // email, name and password.
  const loadedVersions = useRef({
    access: user.access_version,
    profile: user.profile_version,
  })
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    criteriaMode: "all",
    defaultValues: toFormValues(user),
  })

  const loadForm = (fresh: UserPublic) => {
    loadedVersions.current = {
      access: fresh.access_version,
      profile: fresh.profile_version,
    }
    form.reset(toFormValues(fresh))
    setConflict(false)
  }

  const openDialog = () => {
    loadForm(user)
    setIsOpen(true)
  }

  const mutation = useMutation({
    mutationFn: (body: UserAdminUpdate) =>
      UsersService.updateUser({ path: { user_id: user.id }, body }),
    onSuccess: () => {
      showSuccessToast("User updated successfully")
      setIsOpen(false)
      onSuccess()
    },
    onError: (err) => {
      if (isVersionConflict(err)) {
        setConflict(true)
      } else {
        handleError.call(showErrorToast, err)
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["users"] })
    },
  })

  // Reload discards the edits and loads the latest saved user.
  const reload = useMutation({
    mutationFn: async () =>
      (await UsersService.readUserById({ path: { user_id: user.id } })).data,
    onSuccess: loadForm,
    onError: handleError.bind(showErrorToast),
  })

  const onSubmit = (data: FormData) => {
    // Send only the fields the admin changed, so an untouched field can't
    // overwrite a newer value. A typed password is always a change.
    // Each group sends the version it was loaded from, and only when one of
    // its fields changed.
    const dirty = form.formState.dirtyFields
    const body: UserAdminUpdate = {}
    if (dirty.role) body.role = data.role
    if (dirty.is_active) body.is_active = data.is_active
    if (dirty.email) body.email = data.email
    if (dirty.full_name) body.full_name = data.full_name
    if (data.password) body.password = data.password

    if (Object.keys(body).length === 0) {
      // Nothing changed: no request, no version bump.
      setIsOpen(false)
      onSuccess()
      return
    }
    if (dirty.role || dirty.is_active) {
      body.expected_access_version = loadedVersions.current.access
    }
    if (dirty.email || dirty.full_name || data.password) {
      body.expected_profile_version = loadedVersions.current.profile
    }
    mutation.mutate(body)
  }

  return (
    <Dialog open={isOpen} onOpenChange={setIsOpen}>
      <DropdownMenuItem
        onSelect={(e) => e.preventDefault()}
        onClick={openDialog}
      >
        <Pencil />
        Edit User
      </DropdownMenuItem>
      <DialogContent className="sm:max-w-md">
        <Form {...form}>
          <form onSubmit={form.handleSubmit(onSubmit)}>
            <DialogHeader>
              <DialogTitle>Edit User</DialogTitle>
              <DialogDescription>
                Update the user details below.
              </DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 py-4">
              {conflict && (
                <Alert variant="destructive">
                  <AlertDescription className="flex items-center justify-between gap-3">
                    {VERSION_CONFLICT}
                    <LoadingButton
                      type="button"
                      variant="outline"
                      size="sm"
                      loading={reload.isPending}
                      onClick={() => reload.mutate()}
                    >
                      Reload
                    </LoadingButton>
                  </AlertDescription>
                </Alert>
              )}

              <FormField
                control={form.control}
                name="email"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>
                      Email <span className="text-destructive">*</span>
                    </FormLabel>
                    <FormControl>
                      <Input
                        placeholder="Email"
                        type="email"
                        {...field}
                        required
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="full_name"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Full Name</FormLabel>
                    <FormControl>
                      <Input placeholder="Full name" type="text" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="password"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Set Password</FormLabel>
                    <FormControl>
                      <Input
                        placeholder="Password"
                        type="password"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="confirm_password"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Confirm Password</FormLabel>
                    <FormControl>
                      <Input
                        placeholder="Password"
                        type="password"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="role"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Role</FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger className="w-full">
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        {ROLES.map((role) => (
                          <SelectItem key={role} value={role}>
                            {ROLE_LABELS[role]}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="is_active"
                render={({ field }) => (
                  <FormItem className="flex items-center gap-3 space-y-0">
                    <FormControl>
                      <Checkbox
                        checked={field.value}
                        onCheckedChange={field.onChange}
                      />
                    </FormControl>
                    <FormLabel className="font-normal">Is active?</FormLabel>
                  </FormItem>
                )}
              />
            </div>

            <DialogFooter>
              <DialogClose asChild>
                <Button variant="outline" disabled={mutation.isPending}>
                  Cancel
                </Button>
              </DialogClose>
              <LoadingButton
                type="submit"
                loading={mutation.isPending}
                disabled={conflict}
              >
                Save
              </LoadingButton>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}

export default EditUser
