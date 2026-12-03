import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import { type UserPublic, UsersService, type UserUpdateMe } from "@/client"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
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
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { isVersionConflict, VERSION_CONFLICT } from "@/lib/conflict"
import { cn } from "@/lib/utils"
import { handleError } from "@/utils"

const formSchema = z.object({
  full_name: z.string().max(30).optional(),
  email: z.email({ message: "Invalid email address" }),
})

type FormData = z.infer<typeof formSchema>

const toFormValues = (user?: UserPublic | null): FormData => ({
  full_name: user?.full_name ?? undefined,
  email: user?.email ?? "",
})

const UserInformation = () => {
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [editMode, setEditMode] = useState(false)
  const [conflict, setConflict] = useState(false)
  const { user: currentUser } = useAuth()

  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    criteriaMode: "all",
    defaultValues: toFormValues(currentUser),
  })

  // What the form was loaded from when editing started. Changes are compared
  // with these values, not with the refetched current user: comparing with a
  // newer user would send the untouched old value back and undo someone
  // else's change.
  const loaded = useRef({
    values: toFormValues(currentUser),
    version: currentUser?.profile_version,
  })

  const loadForm = (user?: UserPublic | null) => {
    const values = toFormValues(user)
    loaded.current = { values, version: user?.profile_version }
    form.reset(values)
    setConflict(false)
  }

  // Outside edit mode, show the latest saved values.
  useEffect(() => {
    if (!editMode && currentUser) form.reset(toFormValues(currentUser))
  }, [currentUser, editMode, form])

  const startEdit = () => {
    loadForm(currentUser)
    setEditMode(true)
  }

  const mutation = useMutation({
    mutationFn: (data: UserUpdateMe) =>
      UsersService.updateUserMe({ body: data }),
    onSuccess: () => {
      showSuccessToast("User updated successfully")
      setEditMode(false)
    },
    onError: (err) => {
      if (isVersionConflict(err)) {
        setConflict(true)
      } else {
        handleError.call(showErrorToast, err)
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries()
    },
  })

  // Reload discards the edits and loads the latest saved profile.
  const reload = useMutation({
    mutationFn: async () => (await UsersService.readUserMe()).data,
    onSuccess: (user) => {
      loadForm(user)
      queryClient.invalidateQueries({ queryKey: ["currentUser"] })
    },
    onError: handleError.bind(showErrorToast),
  })

  const onSubmit = (data: FormData) => {
    // Send only the fields that differ from what the form was loaded from.
    const before = loaded.current.values
    const updateData: UserUpdateMe = {}
    if ((data.full_name ?? "") !== (before.full_name ?? "")) {
      updateData.full_name = data.full_name
    }
    if (data.email !== before.email) {
      updateData.email = data.email
    }

    if (Object.keys(updateData).length === 0) {
      // Nothing changed: no request, no version bump.
      setEditMode(false)
      return
    }
    updateData.expected_profile_version = loaded.current.version
    mutation.mutate(updateData)
  }

  const onCancel = () => {
    form.reset(loaded.current.values)
    setConflict(false)
    setEditMode(false)
  }

  return (
    <div className="max-w-md">
      <h3 className="text-lg font-semibold py-4">User Information</h3>
      <Form {...form}>
        <form
          onSubmit={form.handleSubmit(onSubmit)}
          className="flex flex-col gap-4"
        >
          {editMode && conflict && (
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
            name="full_name"
            render={({ field }) =>
              editMode ? (
                <FormItem>
                  <FormLabel>Full name</FormLabel>
                  <FormControl>
                    <Input type="text" {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              ) : (
                <FormItem>
                  <FormLabel>Full name</FormLabel>
                  <p
                    className={cn(
                      "py-2 truncate max-w-sm",
                      !field.value && "text-muted-foreground",
                    )}
                  >
                    {field.value || "N/A"}
                  </p>
                </FormItem>
              )
            }
          />

          <FormField
            control={form.control}
            name="email"
            render={({ field }) =>
              editMode ? (
                <FormItem>
                  <FormLabel>Email</FormLabel>
                  <FormControl>
                    <Input type="email" {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              ) : (
                <FormItem>
                  <FormLabel>Email</FormLabel>
                  <p className="py-2 truncate max-w-sm">{field.value}</p>
                </FormItem>
              )
            }
          />

          <div className="flex gap-3">
            {editMode ? (
              <>
                <LoadingButton
                  type="submit"
                  loading={mutation.isPending}
                  disabled={!form.formState.isDirty || conflict}
                >
                  Save
                </LoadingButton>
                <Button
                  type="button"
                  variant="outline"
                  onClick={onCancel}
                  disabled={mutation.isPending}
                >
                  Cancel
                </Button>
              </>
            ) : (
              <Button type="button" onClick={startEdit}>
                Edit
              </Button>
            )}
          </div>
        </form>
      </Form>
    </div>
  )
}

export default UserInformation
