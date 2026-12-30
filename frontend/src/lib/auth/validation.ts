// Mirrors the server's checks in backend/paperlark/auth.py.

import { m } from "../../paraglide/messages";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function passwordHint(): string {
  return m.auth_password_hint();
}

export function emailError(value: string): string | undefined {
  const trimmed = value.trim();
  return !trimmed ? m.auth_email_missing()
    : EMAIL.test(trimmed) ? undefined
    : m.auth_email_invalid();
}

export function newPasswordError(value: string): string | undefined {
  return value.length < 12 ? m.auth_password_too_short() : undefined;
}

export function repeatError(password: string, repeated: string): string | undefined {
  return password === repeated ? undefined : m.auth_passwords_differ();
}
