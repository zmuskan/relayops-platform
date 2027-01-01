# 0013 — No model text reaches a customer, and every loss signal can only stop

**Status:** Accepted, 2027-01-01. The owner asked for both changes before Phase 8 is merged (P8-R01, P8-R04).

## Context
- On a pure policy question a model wrote one paragraph. A word filter removed promises, links and claims about money, but it could not tell that a harmless-looking sentence about policy was false.
- Loss and theft were recognised by word lists, which missed 16 of 50 sentences that they had not been tuned on. Such a ticket could lead to an unblock proposal, and a message after the approval was checked by the same lists.

## Decision: policy answers
- Replies are fixed sentences. `agent/policy_answers.py` holds one for each of 20 policy sections, with the SHA-256 of the section it was checked against. People compared each one with its section; the digest only proves that the section has not changed since.
- Only the best-ranked section can answer, and it is cited. If it has no answer, or its stored text, version or name differs from what was checked, the reply says that staff will write, and cites nothing. Lower-ranked sections are not tried: in the review most of those were about something else.
- The reply calls it "the closest part of our policy", and the case stays open: nobody has measured how often the section found fits the question.
- The stored policy text is not quoted, because it is written as instructions to staff.
- The model's paragraph, its prompt and its word filter are deleted, not switched off. They are in the history before this decision.

## Decision: card unblocks
Each of these can stop an unblock. None can cause or approve one.

1. **The customer must confirm with one fixed sentence:** "I have my card with me and I entered the wrong PIN". It must be the last message of that ticket, and nothing else may be in it (capitals, quotes, commas, full stops and exclamation marks do not matter). Until then the agent asks for it, once. Any other answer goes to a person, and while that ticket is unresolved the agent proposes no unblock for this customer, in any ticket, even if the sentence follows. A confirmation does not undo a sign of loss that the word lists or the model recognised in an earlier message.
2. **The model is asked whether anything suggests a loss** (`possible_loss`). "Yes" sends any ticket, also one about a transfer, to the fraud team. "No" changes nothing else. No usable answer: no unblock. The word lists still apply, whatever the model says.
3. **Once a loss was suspected, by the model or by an escalation to the fraud team, the customer gets no unblock from the agent,** on any ticket, also after the ticket is resolved or if the run broke off. So a second run in which the model says "no" cannot take the first "yes" back.
4. **Other open tickets that mention a card, PIN, ATM, wallet or purse are read as strictly** as the ticket at hand.
5. **Any new message from the customer holds an approved unblock**, in any of their tickets, whatever it says. Each run records how many messages existed when it began; an approval is used only if that count is unchanged for the run that made the proposal. Runs from before this change have no count, so their unblocks are held.

The database gate, the grants, the tool allow-list, the classifier and its threshold are unchanged.

## Alternatives considered
- **Keep the paragraph until it is evaluated:** the evaluation needs a paid model (P4-R04), and until then a false statement would go out.
- **Recognise a wrong PIN in the customer's own words:** built first, and refuted in review. "I never typed a wrong PIN" and "my brother entered the wrong PIN" were accepted, and 14 of 60 new sentences with a sign of loss would have led to a proposal.
- **Longer word lists:** two rounds still missed 15 of 50 new sentences, and 33 of 60 in a harder set about blocked cards.
- **Rely on the model's flag alone:** its quality is unknown until a real model is run.
- **Enforce point 5 in the database:** stronger, but it changes the approval function, which was outside the request.

## Consequences
- Nearly every customer with a blocked card gets one more question, and one who answers "yes" instead of the sentence waits for a person.
- A thief who has the card and the customer's login can send the sentence too. The word lists, the model and the sentence judge what is written, not who writes it.
- A harmless "thank you" also holds the unblock, even one that the approver has read, because nothing records which messages they saw. The proposal then expires, and under the current policy (P5-R01) a person has to help with that card from then on. The approval page says so.
- If the lists and the model both miss a sign of loss in the first message and the customer then sends the sentence, an unblock is proposed. Only the person who approves is left then.
- A confirmation in a ticket that nobody has worked on can serve after the card was unblocked through another ticket and blocked again. It still needs a person's approval.
- A denial that the customer sends as a new ticket, and not as an answer, is judged by the word lists and the model only. The approver of another ticket's proposal is not shown it.
- Staff cannot resolve a ticket or lift an escalation yet, so points 1 and 3 are permanent within the agent once they apply. That includes false alarms: the lists stop 8 of 50 and 2 of 60 harmless sentences in the two sets they were not tuned on.
- A message that arrives in the milliseconds between the check and the execution is not seen.
- A policy edit makes a unit test fail until its answer has been checked again.
- The model's flag is tested with scripted models only. How well a real one recognises a loss is not known.
