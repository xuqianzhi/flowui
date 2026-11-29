// A passing message about the project (an error, or what Clean up did).
import { useCanvas } from "../store/canvas";

export function Notice() {
  const notice = useCanvas((s) => s.notice);
  if (!notice) return null;
  return (
    <div className={`toast toast--${notice.tone}`} role="status">
      {notice.text}
    </div>
  );
}
