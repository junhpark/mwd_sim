import { useErrors } from "../state/errors";
import { S } from "../strings";

/** Errors of the API and of the screen, below the top band until dismissed. */
export function ErrorBar() {
  const items = useErrors((state) => state.items);
  const dismiss = useErrors((state) => state.dismiss);
  if (items.length === 0) return null;
  return (
    <div className="errorbar" role="alert">
      {items.map((item) => (
        <div key={item.id} className="errorbar-item">
          <div className="errorbar-text">
            <strong>{S.errors.title}</strong> {item.message}
            {item.details.length > 0 && (
              <ul>
                {item.details.slice(0, 6).map((line) => (
                  <li key={line} className="mono">
                    {line}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <button className="btn btn-quiet" onClick={() => dismiss(item.id)}>
            {S.common.close}
          </button>
        </div>
      ))}
    </div>
  );
}
