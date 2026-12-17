// axiosClient rejects with { status, message, data }. These helpers read that shape.

/** Human-readable message from an API error, with a fallback. */
export const getErrorMessage = (error, fallback = "Something went wrong.") => {
  if (!error) return fallback;
  const detail = error.data?.detail;
  if (Array.isArray(detail) && detail.length) return detail.map((d) => d?.msg).filter(Boolean).join(", ");
  if (typeof detail === "string") return detail;
  return error.message || fallback;
};

/**
 * Map FastAPI 422 validation errors onto react-hook-form fields.
 * Usage: catch (err) { applyServerErrors(err, form.setError) }
 * Returns true when at least one field error was applied.
 */
export const applyServerErrors = (error, setError) => {
  const detail = error?.data?.detail;
  if (error?.status !== 422 || !Array.isArray(detail)) {
    setError("root", { message: getErrorMessage(error) });
    return false;
  }
  let applied = false;
  for (const item of detail) {
    const field = Array.isArray(item?.loc) ? item.loc.filter((p) => p !== "body").join(".") : null;
    if (field) {
      setError(field, { type: "server", message: item.msg });
      applied = true;
    }
  }
  if (!applied) setError("root", { message: getErrorMessage(error) });
  return applied;
};
