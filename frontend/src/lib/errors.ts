// The interface's text for the codes the server sends with errors (backend/paperlark/api/errors.py)
// and with failed pipeline steps; the server's own message is English only.

import { m } from "../paraglide/messages";

type Params = Record<string, unknown>;

const MESSAGES: Record<string, (params: Params) => string> = {
  bad_request: m.error_bad_request,
  invalid_request: m.error_invalid_request,
  not_found: m.error_not_found,
  conflict: m.error_conflict,
  forbidden: m.error_forbidden,
  method_not_allowed: m.error_method_not_allowed,
  service_unavailable: m.error_service_unavailable,
  database_unavailable: m.error_database_unavailable,
  error: m.error_error,
  authentication_required: m.error_authentication_required,
  invalid_credentials: m.error_invalid_credentials,
  setup_closed: m.error_setup_closed,
  email_taken: m.error_email_taken,
  invitation_invalid: m.error_invitation_invalid,
  invitation_not_found: m.error_invitation_not_found,
  user_not_found: m.error_user_not_found,
  cannot_remove_self: m.error_cannot_remove_self,
  current_password_incorrect: m.error_current_password_incorrect,
  session_not_found: m.error_session_not_found,
  invalid_email: m.error_invalid_email,
  invalid_password: (params) => m.error_invalid_password({ min: String(params.min ?? 12), max: String(params.max ?? 1024) }),
  invalid_name: (params) => m.error_invalid_name({ max: String(params.max ?? 255) }),
  document_not_found: m.error_document_not_found,
  folder_not_found: m.error_folder_not_found,
  suggestion_not_found: m.error_suggestion_not_found,
  folder_name_taken: m.error_folder_name_taken,
  folder_into_itself: m.error_folder_into_itself,
  folder_in_other_library: m.error_folder_in_other_library,
  invalid_folder_name: m.error_invalid_folder_name,
  invalid_folder_path: m.error_invalid_folder_path,
  invalid_file_name: m.error_invalid_file_name,
  already_in_library: m.error_already_in_library,
  photo_needs_folder: m.error_photo_needs_folder,
  not_a_photo_folder: m.error_not_a_photo_folder,
  not_an_image: m.error_not_an_image,
  revision_conflict: m.error_revision_conflict,
  confirm_trash: m.error_confirm_trash,
  invalid_cursor: m.error_invalid_cursor,
  language_locked: m.error_language_locked,
  upload_too_large: m.error_upload_too_large,
  incomplete_upload: m.error_incomplete_upload,
  upload_interrupted: m.error_upload_interrupted,
  upload_failed: m.error_upload_failed,
  upload_not_found: m.error_upload_not_found,
  upload_not_failed: m.error_upload_not_failed,
  upload_results_invalid: m.error_upload_results_invalid,
  invalid_content_length: m.error_invalid_content_length,
  invalid_content_type: m.error_invalid_content_type,
  step_not_found: m.error_step_not_found,
  prerequisite_missing: m.error_prerequisite_missing,
  preview_not_found: m.error_preview_not_found,
  stored_file_unavailable: m.error_stored_file_unavailable,
  step_failed: m.error_step_failed,
  validation_failed: m.error_validation_failed,
  original_storage_failed: m.error_original_storage_failed,
  technical_extraction_failed: m.error_technical_extraction_failed,
  technical_format_not_supported: m.error_technical_format_not_supported,
  content_format_not_supported: m.error_content_format_not_supported,
  content_extraction_failed: m.error_content_extraction_failed,
  photo_description_failed: m.error_photo_description_failed,
  facts_extraction_failed: m.error_facts_extraction_failed,
  registration_failed: m.error_registration_failed,
  folder_matching_failed: m.error_folder_matching_failed,
  embedding_failed: m.error_embedding_failed,
  document_moved: m.error_document_moved,
};

/** The text for an error code, or a general one for a code the interface does not know. */
export function errorText(code: string | null | undefined, params: Params = {}): string {
  const text = code ? MESSAGES[code] : undefined;
  return text ? text(params) : m.error_unknown();
}

/** For a failure without a response, such as a network error. */
export function unreachableText(): string {
  return m.error_network();
}
