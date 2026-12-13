export const Failure = ({ message, onRetry }: { message: string; onRetry: () => void }) => (
  <div role="alert" className="error">
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" />
      <path d="M8 4.75v4M8 11.2v.05" />
    </svg>
    <p>{message}</p>
    <button type="button" onClick={onRetry}>
      Try again
    </button>
  </div>
);
