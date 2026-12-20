TransferPlan lists the proposed legs (quantity, source, destination, batch, expiry, distance) and the verified options the planner chose between. Use it under the map on a case.

Props: `legs` (`{qty, from, to, batch, expiry, km, expiryWarn}`), `options` (`{id, name, detail, picked}`), `selected`, `onSelect`.

- Every option shown has already passed the rules; the badge says "Verified". The AI's pick is labelled "AI chose this".
- A person may switch option only if the role allows it; otherwise render options read-only.
- Distances are straight line. Say so beside the heading.
