import { AppOnboardingGuard } from "./onboarding-guard";

export const dynamic = "force-dynamic";
export const revalidate = 0;

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <AppOnboardingGuard>{children}</AppOnboardingGuard>;
}
