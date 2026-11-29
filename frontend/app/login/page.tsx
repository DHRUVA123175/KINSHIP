/** Sign-in with GitHub (Auth.js). Already signed-in users go straight to the dashboard. */
import { CheckCircle2, ShieldCheck, Users } from "lucide-react";
import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { BrandMark } from "@/components/BrandMark";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { currentUser, signIn } from "@/lib/auth";

export const metadata: Metadata = {
  title: "Sign in",
  description:
    "Sign in to KINSHIP to see the people you care for, their open items, and every cited answer.",
};

const ERRORS: Record<string, string> = {
  OAuthAccountNotLinked: "That GitHub account is linked to a different sign-in.",
  AccessDenied: "GitHub did not grant access. Try again and approve the request.",
  Configuration: "Sign-in is not configured on this server yet.",
};

const POINTS = [
  { icon: CheckCircle2, text: "Every answer links to the record, tool, or guideline it came from." },
  { icon: ShieldCheck, text: "Messages to family or clinicians wait for your approval." },
  { icon: Users, text: "Built for caregivers on a phone and health workers in the field." },
];

function GitHubIcon() {
  return (
    <svg viewBox="0 0 16 16" className="size-4" aria-hidden focusable="false" fill="currentColor">
      <path d="M8 0C3.58 0 0 3.58 0 8a8 8 0 0 0 5.47 7.59c.4.07.55-.17.55-.38v-1.33c-2.23.48-2.7-1.07-2.7-1.07-.36-.92-.89-1.17-.89-1.17-.73-.5.06-.49.06-.49.8.06 1.23.83 1.23.83.72 1.22 1.88.87 2.34.66.07-.52.28-.87.5-1.07-1.78-.2-3.65-.89-3.65-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48v2.2c0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
    </svg>
  );
}

export default async function LoginPage(props: PageProps<"/login">) {
  if (await currentUser()) redirect("/dashboard");
  const params = await props.searchParams;
  const errorKey = typeof params.error === "string" ? params.error : null;
  const errorMessage = errorKey ? (ERRORS[errorKey] ?? "Sign-in did not complete. Please try again.") : null;

  return (
    <main id="main" className="grid min-h-dvh place-items-center bg-gradient-to-b from-secondary/60 to-background px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-8 flex items-center justify-center gap-3">
          <BrandMark className="size-10" />
          <span className="text-2xl font-semibold tracking-tight">KINSHIP</span>
        </div>
        <Card>
          <CardHeader>
            <CardTitle>
              <h1 className="text-xl">Sign in to your care workspace</h1>
            </CardTitle>
            <CardDescription>
              See what needs you today, what changed, and where each answer came from.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            {errorMessage ? (
              <Alert variant="destructive">
                <AlertTitle>Could not sign you in</AlertTitle>
                <AlertDescription>{errorMessage}</AlertDescription>
              </Alert>
            ) : null}
            <form
              action={async () => {
                "use server";
                await signIn("github", { redirectTo: "/dashboard" });
              }}
            >
              <Button type="submit" size="lg" className="h-12 w-full text-base">
                <GitHubIcon />
                Continue with GitHub
              </Button>
            </form>
            <ul className="flex flex-col gap-3 text-sm text-muted-foreground">
              {POINTS.map(({ icon: Icon, text }) => (
                <li key={text} className="flex gap-3">
                  <Icon className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
                  <span>{text}</span>
                </li>
              ))}
            </ul>
          </CardContent>
          <CardFooter>
            <p className="text-xs text-muted-foreground">
              KINSHIP supports care coordination. It does not diagnose, prescribe, or give legal advice. In an
              emergency, call your local emergency number.
            </p>
          </CardFooter>
        </Card>
      </div>
    </main>
  );
}
