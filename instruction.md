I am planning to build an agentic solution to parse notes CPT codes and detect if it is undercoded which is not possible to do it manually.

- Instruction
 * I want to leverage Agent framework for the development.
 * Strictly follow Microsoft Agent Framework SDK for development.
 * Add GUI to visualize the Agentic workflow.
 * I am Primarily looking for three agent in that workflow -  NoteExactator,NoteProcessing, ResultReviewer
* "NoteExactator Agent" - Refer below description about this agent,  I have provided sample prompt for the same in "promptextraction.md" file.  Refer it for additional context and final prompt generation.  You can optimize it if needed.

      Clinical-to-Structured Extraction (LLM or hybrid NLP)

            Parse the note into a structured “encounter facts” JSON:

            Problems addressed (acute/chronic, stability, severity)
            Data reviewed/analyzed (tests, external notes, independent historian, interpretation, discussions)
            Risk of management (Rx management, surgery decision, hospitalization consideration, etc.)
            Procedures performed (with key elements: site, technique, consent, supplies, complexity)
            Total time (if documented) + time activities

* "NoteProcessing Agent" - Refer below description about this agent,  I have provided sample prompt for the same in "promptprocessing.md" file.  Refer it for additional context and final prompt generation.  You can optimize it if needed.

            Apply deterministic rules for:

            E/M leveling logic (MDM/time)
            Bundling/modifiers (basic checks)
            Specialty templates and payer policy constraints (if you have them)


            Use the LLM again only to:

            Explain why the note supports a level
            Identify missing documentation that prevents higher level
            Provide a coder-ready audit summary

* "Reviewer Agent"  -  This agent reviews the quality of "NoteExactator Agent" & "NoteProcessing Agent" agents.



   - it will generate quality score from 1 to 10. 
   - it will provide reasoning for the score, gap in prior processing
   - it will suggestions and logical fix for the gaps which was missed by other agents.
   - If score is below 7, then it pass on their feedback to respective agent to fix it.


* Agents can be sequential with human in loop to do final sign-off after reviewer processing.
* In the first iteration, Agent solution can take it own call and can loop back itself when review quality is below 7
* If in second iteration, review reviewer score is less than 7 the before looping back again for the second time, It needs to seek advice from human in loop to accept review or reject review
* If accepted, provide final outcome and review comments and close the workflow
* If rejected , it is will loop again to fix the required suggestion.
* Any iteration which is more than 1, require human approval.
* use reasoning model for processing and reviewer, though extraction can be chat completion model
* use CPTCodeAutomation folder for the development.
* Validate code for syntax, logical errors