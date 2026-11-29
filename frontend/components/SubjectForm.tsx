"use client";

/**
 * Create or edit a person (subject).
 *
 * Create sends app, timezone, locale, profile, and contacts. Edit merges profile keys with
 * optimistic concurrency (`expected_version`) and can add contacts; the backend never returns
 * stored phone numbers, so existing contacts are listed by channel only.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useMemo, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { z } from "zod";

import { ChannelIndicator } from "@/components/ChannelIndicator";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import {
  ApiRequestError,
  browserApi,
  CONTACT_CHANNELS,
  contactInputSchema,
  type AppId,
  type ContactChannel,
  type ContactInput,
  type JsonObject,
  type Subject,
} from "@/lib/api";
import { queryKeys } from "@/lib/queries";
import { APP_LABELS, dischargeOf, medicationsOf, profileString, type Medication } from "@/lib/subject";
import { cn } from "@/lib/utils";

type FormState = {
  appId: AppId;
  preferredName: string;
  relationship: string;
  dischargeDate: string;
  dischargeFacility: string;
  timezone: string;
  locale: string;
  medications: Medication[];
  contacts: ContactInput[];
};

type Errors = Partial<Record<string, string>>;

const CHANNEL_LABEL: Record<ContactChannel, string> = { sms: "SMS", whatsapp: "WhatsApp", ussd: "USSD" };

const formSchema = z.object({
  preferredName: z.string().trim().max(80, "Keep it under 80 characters"),
  relationship: z.string().trim().max(40, "Keep it under 40 characters"),
  timezone: z.string().min(1, "Choose a time zone"),
  locale: z.string().regex(/^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$/, "Use a language tag such as en-US or sw-KE"),
});

function initialState(subject: Subject | undefined): FormState {
  const browserZone = typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "UTC";
  if (!subject) {
    return {
      appId: "a_family_caregiver",
      preferredName: "",
      relationship: "",
      dischargeDate: "",
      dischargeFacility: "",
      timezone: browserZone || "UTC",
      locale: "en-US",
      medications: [],
      contacts: [],
    };
  }
  const discharge = dischargeOf(subject.profile);
  return {
    appId: subject.app_id === "b_post_discharge" ? "b_post_discharge" : "a_family_caregiver",
    preferredName: profileString(subject.profile, "preferred_name") ?? "",
    relationship: profileString(subject.profile, "relationship") ?? "",
    dischargeDate: discharge?.date ?? "",
    dischargeFacility: discharge?.facility ?? "",
    timezone: subject.timezone,
    locale: subject.locale,
    medications: medicationsOf(subject.profile),
    contacts: [],
  };
}

function profileFrom(state: FormState): JsonObject {
  const medications = state.medications
    .map((med) => ({ name: med.name.trim(), dose: med.dose.trim(), schedule: med.schedule.trim() }))
    .filter((med) => med.name);
  const profile: JsonObject = {
    preferred_name: state.preferredName.trim(),
    medications,
  };
  if (state.appId === "a_family_caregiver") profile.relationship = state.relationship.trim();
  if (state.appId === "b_post_discharge") {
    profile.discharge = { date: state.dischargeDate, facility: state.dischargeFacility.trim() };
  }
  return profile;
}

function validate(state: FormState): Errors {
  const errors: Errors = {};
  const parsed = formSchema.safeParse(state);
  if (!parsed.success) {
    for (const issue of parsed.error.issues) errors[String(issue.path[0])] ??= issue.message;
  }
  state.medications.forEach((med, index) => {
    if (!med.name.trim() && (med.dose.trim() || med.schedule.trim())) errors[`med-${index}`] = "Add the medication name";
  });
  state.contacts.forEach((contact, index) => {
    const result = contactInputSchema.safeParse(contact);
    if (!result.success) errors[`contact-${index}`] = result.error.issues[0]?.message ?? "Check this number";
  });
  return errors;
}

function FieldError({ id, message }: { id: string; message: string | undefined }) {
  if (!message) return null;
  return (
    <p id={id} className="text-sm text-destructive">
      {message}
    </p>
  );
}

export function SubjectForm({ subject, onSaved }: { subject?: Subject; onSaved?: () => void }) {
  const editing = subject !== undefined;
  const router = useRouter();
  const queryClient = useQueryClient();
  const formId = useId();
  const [state, setState] = useState<FormState>(() => initialState(subject));
  const [errors, setErrors] = useState<Errors>({});
  const timezones = useMemo(() => {
    const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
    return Array.from(new Set(["UTC", state.timezone, ...zones]));
  }, [state.timezone]);

  const mutation = useMutation({
    mutationFn: async (form: FormState) => {
      const contacts = form.contacts.map((c) => contactInputSchema.parse(c));
      if (subject) {
        return browserApi.patchSubject(subject.subject_id, {
          profile: profileFrom(form),
          contacts: contacts.length ? contacts : undefined,
          expected_version: subject.version,
        });
      }
      return browserApi.createSubject({
        app_id: form.appId,
        timezone: form.timezone,
        locale: form.locale,
        profile: profileFrom(form),
        contacts,
      });
    },
    onSuccess: async (saved) => {
      queryClient.setQueryData(queryKeys.subject(saved.subject_id), saved);
      await queryClient.invalidateQueries({ queryKey: queryKeys.subjects, exact: true });
      toast.success(editing ? "Changes saved" : "Person added");
      if (editing) {
        router.refresh();
        onSaved?.();
      } else {
        router.push(`/subjects/${saved.subject_id}`);
      }
    },
    onError: (error) => {
      if (error instanceof ApiRequestError && error.code === "version_conflict") {
        toast.error("This record changed in another window. Reload to see the latest, then try again.");
      } else if (error instanceof ApiRequestError && error.code === "contact_in_use") {
        toast.error("One of those numbers is already registered to someone else.");
      } else if (error instanceof ApiRequestError && error.code === "contacts_not_configured") {
        toast.error("Phone contacts are not enabled on this server yet. Save without them.");
      } else {
        toast.error(error instanceof ApiRequestError ? error.message : "Could not save. Try again.");
      }
    },
  });

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setState((current) => ({ ...current, [key]: value }));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const found = validate(state);
    setErrors(found);
    if (Object.keys(found).length > 0) {
      toast.error("Check the highlighted fields.");
      return;
    }
    mutation.mutate(state);
  };

  const field = (name: string) => `${formId}-${name}`;
  const isA = state.appId === "a_family_caregiver";

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6" aria-busy={mutation.isPending}>
      {!editing ? (
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-2 text-sm font-medium">Who is this for?</legend>
          <RadioGroup
            value={state.appId}
            onValueChange={(value) => update("appId", value as AppId)}
            className="grid gap-3 sm:grid-cols-2"
          >
            {(Object.keys(APP_LABELS) as AppId[]).map((appId) => (
              <Label
                key={appId}
                htmlFor={field(appId)}
                className={cn(
                  "flex cursor-pointer items-start gap-3 rounded-lg border p-4 font-normal",
                  state.appId === appId && "border-primary bg-secondary/60",
                )}
              >
                <RadioGroupItem id={field(appId)} value={appId} className="mt-0.5" />
                <span className="flex flex-col gap-1">
                  <span className="font-medium">{APP_LABELS[appId].long}</span>
                  <span className="text-sm text-muted-foreground">
                    {appId === "a_family_caregiver"
                      ? "A parent or relative you help look after."
                      : "Someone recently home from hospital, followed by a health worker."}
                  </span>
                </span>
              </Label>
            ))}
          </RadioGroup>
        </fieldset>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor={field("preferredName")}>What do you call them?</Label>
          <Input
            id={field("preferredName")}
            value={state.preferredName}
            onChange={(e) => update("preferredName", e.target.value)}
            placeholder={isA ? "Mom, Rosa" : "Amina W."}
            autoComplete="off"
            aria-invalid={Boolean(errors.preferredName)}
            aria-describedby={errors.preferredName ? field("preferredName-error") : undefined}
          />
          <FieldError id={field("preferredName-error")} message={errors.preferredName} />
        </div>
        {isA ? (
          <div className="flex flex-col gap-2">
            <Label htmlFor={field("relationship")}>Your relationship</Label>
            <Input
              id={field("relationship")}
              value={state.relationship}
              onChange={(e) => update("relationship", e.target.value)}
              placeholder="Mother"
              autoComplete="off"
              aria-invalid={Boolean(errors.relationship)}
            />
            <FieldError id={field("relationship-error")} message={errors.relationship} />
          </div>
        ) : (
          <>
            <div className="flex flex-col gap-2">
              <Label htmlFor={field("dischargeDate")}>Discharge date</Label>
              <Input
                id={field("dischargeDate")}
                type="date"
                value={state.dischargeDate}
                onChange={(e) => update("dischargeDate", e.target.value)}
              />
            </div>
            <div className="flex flex-col gap-2 sm:col-span-2">
              <Label htmlFor={field("dischargeFacility")}>Discharging facility</Label>
              <Input
                id={field("dischargeFacility")}
                value={state.dischargeFacility}
                onChange={(e) => update("dischargeFacility", e.target.value)}
                autoComplete="off"
              />
            </div>
          </>
        )}
        <div className="flex flex-col gap-2">
          <Label htmlFor={field("timezone")}>Time zone</Label>
          <Select value={state.timezone} onValueChange={(value) => update("timezone", value)} disabled={editing}>
            <SelectTrigger id={field("timezone")} className="w-full" aria-describedby={editing ? field("tz-help") : undefined}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent className="max-h-72">
              {timezones.map((zone) => (
                <SelectItem key={zone} value={zone}>
                  {zone.replaceAll("_", " ")}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {editing ? (
            <p id={field("tz-help")} className="text-xs text-muted-foreground">
              Set when the person was added.
            </p>
          ) : null}
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={field("locale")}>Language</Label>
          <Input
            id={field("locale")}
            value={state.locale}
            onChange={(e) => update("locale", e.target.value)}
            disabled={editing}
            placeholder="en-US"
            autoComplete="off"
            aria-invalid={Boolean(errors.locale)}
            aria-describedby={errors.locale ? field("locale-error") : undefined}
          />
          <FieldError id={field("locale-error")} message={errors.locale} />
        </div>
      </div>

      <Separator />

      <fieldset className="flex flex-col gap-3">
        <legend className="text-sm font-medium">Medications</legend>
        <p className="text-sm text-muted-foreground">
          List what they take now, as written on the label. KINSHIP uses this to check sources; it never changes
          doses.
        </p>
        {state.medications.map((med, index) => (
          <div key={index} className="grid gap-2 rounded-lg border p-3 sm:grid-cols-[1fr_8rem_1fr_auto] sm:items-end">
            {(["name", "dose", "schedule"] as const).map((key) => (
              <div key={key} className="flex flex-col gap-1">
                <Label htmlFor={field(`med-${index}-${key}`)} className="text-xs text-muted-foreground">
                  {key === "name" ? "Name" : key === "dose" ? "Dose" : "When"}
                </Label>
                <Input
                  id={field(`med-${index}-${key}`)}
                  value={med[key]}
                  placeholder={key === "name" ? "Lisinopril" : key === "dose" ? "10 mg" : "Every morning"}
                  autoComplete="off"
                  aria-invalid={key === "name" && Boolean(errors[`med-${index}`])}
                  onChange={(e) =>
                    update(
                      "medications",
                      state.medications.map((item, i) => (i === index ? { ...item, [key]: e.target.value } : item)),
                    )
                  }
                />
              </div>
            ))}
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`Remove medication ${index + 1}`}
              onClick={() => update("medications", state.medications.filter((_, i) => i !== index))}
            >
              <Trash2 className="size-4" aria-hidden />
            </Button>
            <FieldError id={field(`med-${index}-error`)} message={errors[`med-${index}`]} />
          </div>
        ))}
        <Button
          type="button"
          variant="outline"
          className="w-fit"
          onClick={() => update("medications", [...state.medications, { name: "", dose: "", schedule: "" }])}
        >
          <Plus className="size-4" aria-hidden /> Add medication
        </Button>
      </fieldset>

      <Separator />

      <fieldset className="flex flex-col gap-3">
        <legend className="text-sm font-medium">Phone contacts</legend>
        <p className="text-sm text-muted-foreground">
          Messages from these numbers are routed to this person. Numbers are stored only as a one-way code and are
          never shown again.
        </p>
        {subject && subject.contact_channels.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">On file:</span>
            {subject.contact_channels.map((channel) => (
              <ChannelIndicator key={channel} channel={channel} />
            ))}
          </div>
        ) : null}
        {state.contacts.map((contact, index) => (
          <div key={index} className="grid gap-2 rounded-lg border p-3 sm:grid-cols-[10rem_1fr_auto] sm:items-end">
            <div className="flex flex-col gap-1">
              <Label htmlFor={field(`contact-${index}-channel`)} className="text-xs text-muted-foreground">
                Channel
              </Label>
              <Select
                value={contact.channel}
                onValueChange={(value) =>
                  update(
                    "contacts",
                    state.contacts.map((item, i) => (i === index ? { ...item, channel: value as ContactChannel } : item)),
                  )
                }
              >
                <SelectTrigger id={field(`contact-${index}-channel`)} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CONTACT_CHANNELS.map((channel) => (
                    <SelectItem key={channel} value={channel}>
                      {CHANNEL_LABEL[channel]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor={field(`contact-${index}-address`)} className="text-xs text-muted-foreground">
                Phone number
              </Label>
              <Input
                id={field(`contact-${index}-address`)}
                type="tel"
                inputMode="tel"
                autoComplete="off"
                placeholder="+15555550100"
                value={contact.address}
                aria-invalid={Boolean(errors[`contact-${index}`])}
                aria-describedby={errors[`contact-${index}`] ? field(`contact-${index}-error`) : undefined}
                onChange={(e) =>
                  update(
                    "contacts",
                    state.contacts.map((item, i) => (i === index ? { ...item, address: e.target.value } : item)),
                  )
                }
              />
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`Remove contact ${index + 1}`}
              onClick={() => update("contacts", state.contacts.filter((_, i) => i !== index))}
            >
              <Trash2 className="size-4" aria-hidden />
            </Button>
            <FieldError id={field(`contact-${index}-error`)} message={errors[`contact-${index}`]} />
          </div>
        ))}
        <Button
          type="button"
          variant="outline"
          className="w-fit"
          onClick={() =>
            update("contacts", [...state.contacts, { channel: isA ? "whatsapp" : "sms", address: "" }])
          }
        >
          <Plus className="size-4" aria-hidden /> Add a number
        </Button>
      </fieldset>

      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="lg" disabled={mutation.isPending}>
          {mutation.isPending ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
          {editing ? "Save changes" : "Add person"}
        </Button>
        {!editing ? (
          <Button type="button" variant="ghost" size="lg" onClick={() => router.back()}>
            Cancel
          </Button>
        ) : null}
      </div>
    </form>
  );
}
