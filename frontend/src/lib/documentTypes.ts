// Names of the document types the server knows (DocumentType in backend/paperlark/pipeline/facts/prompt.py).

import { m } from "../paraglide/messages";

const NAMES: Record<string, () => string> = {
  invoice: m.common_document_type_invoice,
  credit_note: m.common_document_type_credit_note,
  receipt: m.common_document_type_receipt,
  order: m.common_document_type_order,
  order_confirmation: m.common_document_type_order_confirmation,
  quote: m.common_document_type_quote,
  delivery_note: m.common_document_type_delivery_note,
  contract: m.common_document_type_contract,
  statement: m.common_document_type_statement,
  payslip: m.common_document_type_payslip,
  notice: m.common_document_type_notice,
  letter: m.common_document_type_letter,
  certificate: m.common_document_type_certificate,
  application: m.common_document_type_application,
  manual: m.common_document_type_manual,
  report: m.common_document_type_report,
  other: m.common_document_type_other,
};

/** The type's name in the interface language; an unknown type reads as its words, e.g. "tax_form" as "tax form". */
export function documentTypeName(type: string): string {
  return NAMES[type]?.() ?? type.split("_").join(" ");
}
