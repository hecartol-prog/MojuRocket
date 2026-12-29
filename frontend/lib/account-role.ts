export type SignupRole = "buyer" | "manufacturer";
export type RegistrationRole = "buyer" | "supplier";

export function signupRole(value: string | null | undefined): SignupRole {
  return value === "manufacturer" ? "manufacturer" : "buyer";
}

export function registrationRole(role: SignupRole): RegistrationRole {
  return role === "manufacturer" ? "supplier" : "buyer";
}

export function signupDestination(role: SignupRole): "/app/projects/new" | "/portal" {
  return role === "manufacturer" ? "/portal" : "/app/projects/new";
}

export function isSupplierAccount(status: { is_supplier?: boolean; role?: string | null }): boolean {
  return status.is_supplier === true || status.role === "supplier";
}
