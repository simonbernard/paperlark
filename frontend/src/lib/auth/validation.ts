// Mirrors the server's checks in backend/paperlark/auth.py.

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export const PASSWORD_HINT = "At least 12 characters.";

export function emailError(value: string): string | undefined {
  const trimmed = value.trim();
  return !trimmed ? "Enter your email address."
    : EMAIL.test(trimmed) ? undefined
    : "Enter a valid email address, like name@example.com.";
}

export function newPasswordError(value: string): string | undefined {
  return value.length < 12 ? "Use at least 12 characters." : undefined;
}

export function repeatError(password: string, repeated: string): string | undefined {
  return password === repeated ? undefined : "The passwords do not match.";
}

/** The server's explanation, without the status code in front. */
export function reason(text: string): string {
  return text.replace(/^HTTP \d+: /, "");
}
