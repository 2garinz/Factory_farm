/**
 * Typed domain and HTTP-mapped error hierarchy (REQ-001..REQ-010).
 */

export type ErrorCode =
  | "VALIDATION_ERROR"
  | "INVALID_CAFE_ID"
  | "INVALID_PHONE"
  | "CONSENT_REQUIRED"
  | "INVALID_CREDENTIALS"
  | "UNAUTHORIZED"
  | "FORBIDDEN"
  | "NOT_FOUND"
  | "METHOD_NOT_ALLOWED"
  | "DUPLICATE_PHONE"
  | "USUAL_RECIPE_NOT_SET"
  | "UNDO_WINDOW_EXPIRED"
  | "ORDER_ALREADY_CANCELLED"
  | "CONFLICT";

export class AppError extends Error {
  readonly status: number;
  readonly code: ErrorCode | string;
  readonly fieldErrors?: Record<string, string>;
  readonly details?: Record<string, unknown>;

  constructor(
    status: number,
    code: ErrorCode | string,
    message: string,
    fieldErrors?: Record<string, string>,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = "AppError";
    this.status = status;
    this.code = code;
    this.fieldErrors = fieldErrors;
    this.details = details;
  }

  toJSON(): Record<string, unknown> {
    const payload: Record<string, unknown> = {
      error: this.message,
      code: this.code,
      ...(this.details ?? {}),
    };
    if (this.fieldErrors && Object.keys(this.fieldErrors).length > 0) {
      payload.field_errors = this.fieldErrors;
    }
    return payload;
  }
}

export function validationError(
  message: string,
  fieldErrors?: Record<string, string>,
  code: ErrorCode = "VALIDATION_ERROR",
): AppError {
  return new AppError(400, code, message, fieldErrors);
}

export function invalidCafeIdError(message = "Invalid or unknown cafe_id"): AppError {
  return new AppError(400, "INVALID_CAFE_ID", message, { cafe_id: message });
}

export function invalidPhoneError(
  message = "Phone number must match +7XXXXXXXXXX or strict E.164 (+<10..15 digits>)",
): AppError {
  return new AppError(400, "INVALID_PHONE", message, { phone: message });
}

export function consentRequiredError(
  message = "Personal data processing consent is required",
): AppError {
  return new AppError(400, "CONSENT_REQUIRED", message, { consent_accepted: message });
}

export function unauthorizedError(
  message = "Authentication required",
  code: "UNAUTHORIZED" | "INVALID_CREDENTIALS" = "UNAUTHORIZED",
): AppError {
  return new AppError(401, code, message);
}

export function forbiddenError(message = "Insufficient permissions"): AppError {
  return new AppError(403, "FORBIDDEN", message);
}

export function notFoundError(message = "Resource not found"): AppError {
  return new AppError(404, "NOT_FOUND", message);
}

export function methodNotAllowedError(message = "Method not allowed"): AppError {
  return new AppError(405, "METHOD_NOT_ALLOWED", message);
}

export function duplicatePhoneError(
  existingCustomerId: number,
  existingCustomerName: string,
): AppError {
  return new AppError(
    409,
    "DUPLICATE_PHONE",
    "Customer with this phone already exists",
    undefined,
    {
      existing_customer_id: existingCustomerId,
      existing_customer_name: existingCustomerName,
    },
  );
}

export function usualRecipeNotSetError(): AppError {
  return new AppError(409, "USUAL_RECIPE_NOT_SET", "Usual recipe is not set for this customer");
}

export function undoWindowExpiredError(): AppError {
  return new AppError(409, "UNDO_WINDOW_EXPIRED", "10-second undo window has expired");
}

export function orderAlreadyCancelledError(): AppError {
  return new AppError(409, "ORDER_ALREADY_CANCELLED", "Order is already cancelled");
}
