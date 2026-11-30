## ADDED Requirements

### Requirement: Ask about chosen recordings
With a summaries server set up, Studio SHALL offer an Ask view beside the transcript that answers
questions from the transcripts in its scope, using the server, model and key of summaries. The
scope SHALL be the shown recording (or linked set) by default, and the user SHALL be able to
widen it to other recordings and whole collections from the view, and to open it with several
selected recordings or a collection from the list's menus. A widened scope SHALL stay while the
user follows citations, until the user returns it to the shown recording or starts over.

#### Scenario: Not sure which meeting
- **WHEN** the user selects three recordings, chooses Ask…, and asks where a price was agreed
- **THEN** the answer cites the recording and time where it was said, and clicking the citation
  plays that recording from there while the view keeps the three in scope

### Requirement: Conversations are kept
Ask SHALL save each question and answer as soon as the answer arrives, in a file per scope: the
recording's folder for one recording, the data folder for several, a set or a collection. Showing
a scope again SHALL show its conversation, and Earlier SHALL list the conversations about several
recordings. Start over SHALL delete the conversation only after the user confirms. Only the last
six turns SHALL be sent with a new question.

#### Scenario: Leaving and coming back
- **WHEN** the user asks about a recording, opens another one before the answer arrives, and
  comes back
- **THEN** the question and its answer are there, and they are still there after Echo restarts

### Requirement: No answer without enough information
Ask SHALL instruct the model to answer only from the transcripts sent, and, when they do not hold
enough to answer, to say so first and not answer, quoting the passages that come closest with
their citations, or saying that nothing related was said.

#### Scenario: Not discussed
- **WHEN** the user asks about something the meetings in scope did not cover
- **THEN** the reply says there is not enough information and quotes the closest passages with
  their times, without an answer made up around them

### Requirement: What is sent
Ask SHALL send the transcripts in scope whole, with times and speaker names, while they fit in
one request's budget; beyond it, the recordings that mention the question's words most SHALL go
whole and the rest by their summary or title, and the view SHALL say how many went whole. With
Anthropic the transcripts SHALL be marked for prompt caching.

#### Scenario: A large collection
- **WHEN** the user asks about a collection larger than the budget
- **THEN** the view says how many recordings were read whole, and the answer can point at a
  recording read only by its summary as a place to look

### Requirement: Ask from the command line
`echo-app ask "QUESTION" ID...` and `echo-app ask "QUESTION" --collection NAME` SHALL print the
answer with its citations; `--json` SHALL print the answer, the recordings in scope with how each
was sent, and the citations resolved to recording ids and seconds. Without a server it SHALL
exit 3, as `summarize` does.

#### Scenario: An agent asks a collection
- **WHEN** an agent runs `echo-app ask "¿qué precio se acordó?" --collection Acme --json`
- **THEN** it gets the answer and, per citation, the recording id and the second it points at
