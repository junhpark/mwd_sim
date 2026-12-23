import { Link } from "react-router-dom";

import { S } from "../strings";

export function Placeholder({ title, text }: { title: string; text?: string }) {
  return (
    <div className="page">
      <h1>{title}</h1>
      <p className="muted">{text ?? S.common.notBuilt}</p>
      <Link to="/">{S.common.toHome}</Link>
    </div>
  );
}
