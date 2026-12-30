import type { Component } from "svelte";

/** A Lucide icon, or any component taking the same props. */
export type IconComponent = Component<{ size?: number; "aria-hidden"?: "true" }>;

/** A choice in a select or picker. */
export type Option<T extends string = string> = { value: T; label: string };
