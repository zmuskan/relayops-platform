import { Link } from "react-router";

import { PageHeader } from "../components/ui";

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Page not found" />
      <p>
        There is nothing at this address. <Link to="/tickets">Go to the tickets</Link>
      </p>
    </>
  );
}
