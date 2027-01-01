# 0013 — No model text reaches a customer, and every loss signal can only stop

**Status:** Accepted, 2027-01-01. The owner asked for both changes before Phase 8 is merged (P8-R01, P8-R04).

## Context
- On a pure policy question a model wrote one paragraph. A word filter removed promises, links and claims about money, but it could not tell that a harmless-looking sentence about policy was false.
- Loss and theft were recognised by word lists, which missed 16 of 50 sentences that they had not been tuned on. Such a ticket could lead to an unblock proposal, and a message after the approval was checked by the same lists.

## Decision: policy answers
- Replies are fixed sentences. `agent/policy_answers.py` holds one for each of 20 policy sections, with the SHA-256 of the section it was checked against.
- The best-ranked section with an answer is used and cited. If its stored text, version or name differs from what was checked, it is passed over. Without an answer the reply says that staff will write, and cites nothing.
- The case stays open either way: nobody has measured how often the section found fits the question.
- The stored policy text is not quoted, because it is written as instructions to staff.
- The model's paragraph, its prompt and its word filter are deleted, not switched off. They are in the history before this decision.

## Decision: card unblocks
Each of these can stop an unblock. None can cause or approve one.

1. **The customer must say that a wrong PIN is the cause.** If not, the agent asks once whether the card is with them and whether they entered a wrong PIN. If the answer does not say it either, a person gets the case. This list fails safe: unknown wording leads to a question, not to an unblock.
2. **The model is asked whether anything suggests a loss** (`possible_loss`). "Yes" sends any ticket to the fraud team. "No" changes nothing else. No usable answer: no unblock. The word lists still apply, whatever the model says.
3. **Any new message from the customer holds an approved unblock**, in any of their tickets, whatever it says. Each run records how many messages existed when it began; an approval is used only if that count is unchanged for the run that made the proposal.
4. An open escalation to the fraud team on another ticket of the customer stops an unblock.

The database gate, the grants, the tool allow-list, the classifier and its threshold are unchanged.

## Alternatives considered
- **Keep the paragraph until it is evaluated:** the evaluation needs a paid model (P4-R04), and until then a false statement would go out.
- **Longer word lists:** two rounds still missed a third of new wordings.
- **Rely on the model's flag alone:** its quality is unknown until a real model is run.
- **Enforce point 3 in the database:** stronger, but it changes the approval function, which was outside the request.

## Consequences
- Customers who do not mention a wrong PIN get one more question.
- A harmless "thank you" after the approval also holds the unblock. The proposal then expires, and under the current policy (P5-R01) a person has to help with that card from then on.
- A message that arrives in the milliseconds between the check and the execution is not seen.
- A policy edit makes a unit test fail until its answer has been checked again.
- The model's flag is tested with scripted models only. How well a real one recognises a loss is not known.
