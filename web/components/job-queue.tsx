/** In the order a job moves through them. Matches `monitor.py`, `queue.py` and `worker.py` in the backend. */
const STEPS = [
  { name: "Check", text: "Looks at each watched API on a schedule", tickets: 0 },
  { name: "Queue", text: "Each breaking change waits here as one job", tickets: 3 },
  { name: "Worker", text: "Takes one job at a time and starts the agents", tickets: 1 },
  { name: "Result", text: "Saves a report, or opens a pull request", tickets: 0 },
];

/** How work reaches the agents. An explanation, not the state of the real queue. */
export function JobQueue() {
  return (
    <section className="job-queue" aria-labelledby="job-queue">
      <h2 id="job-queue">How work reaches the agents</h2>
      <p>The queue and its worker live in the home Sprite.</p>
      <ol>
        {STEPS.map(({ name, text, tickets }) => (
          <li key={name} className={name.toLowerCase()}>
            <strong>
              {name}
              {tickets > 0 && (
                <span className="tickets" aria-hidden="true">{Array.from({ length: tickets }, (_, index) => <i key={index} />)}</span>
              )}
            </strong>
            <small>{text}</small>
          </li>
        ))}
      </ol>
      <p className="retry"><span aria-hidden="true">↺</span> A job that fails goes back to the queue. After three tries, it stops.</p>
    </section>
  );
}
