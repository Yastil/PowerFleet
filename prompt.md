I had the following ideas for making the user experience more seamless and minimising the cost of the system. Tell me what you think

The UI should follow Google search
    - Instead of google as the logo, we can use 'Aura'
    - Below the search box, we can have a button that 'Sample Questions'
        - When this button is client a list of sample questions appears below
        - When a user clicks a question, it pastes it in the search box and initiates the search
    - When a result is returned, it is returned beneath the search box and button for example questions in its own block
        - The search box and logo should shift slightly vertically upward to accomodate the result box
    - Above the logo should be input boxes for the API keys

I think the repo should be available in GitHub as it needs to be downloaded by the evaluators

The process flow:
- LangGraph seems like the best orchastration platform for this sytem
1. A query is submitted
2. BM25 retrieves the results
3. We then pass the results and meta data of the tables in the prompt sent to a capable model
4. The model decides if it can formulate a solution based on the provided data
    - If not it writes a SQL prompt to get data from the structured database or modifies the query
        - The modified query and/or prompt gets executed locally and results are returned
    - The results are then looped back into the model via a prompt (through the API)
        - The model repeats the process until it is able to provide an answer



- The list of questions that appear when the button is clicked should include all the the questions
- When the prompt is submitted, show the results box with colours going around the boarder to indicate that the answer is loading and text in the box that says 'Thinking...'
- We should keep the API key on the main search screen. 
    - This is an assessment, if the user was to use the tool, they have to supply the key
        - It's like a key to a vehicle
    - The system should store the key, just get it from the UI everytime a model call is made
- Also include in the prompt that the model should tell me what it needs me to do, e.g.,
    - set-up a GitHub repo
    - get API keys (with instructions)
- The prompt should define how the model should contruct the call to the database
- In this setup, the model does not access the databases, that is done by BM25 and the query tool for the structred data
- Also I do not understand your proposed workflow. Explain it in simple terms


- It is too complicated to deterministically generate a query, hence why I suggested that every question requires a model call. What do you think?
- Perhaps we can use the decisions API to choose the model based on the question complexity to minimise cost?

- The prompt of the Decisions API should also include the BM25 results + the structured data metadata
    - This means that BM25 should run first
    - This will help luna select the best possible model
- Do you think we should include more models in the options?

Give me the updated prompt

I am unable to paste in the API key box - fix this
I want the UI to match google search UI. Use the similar colours, font, dimensions, spacing etc.
Make the Aura logo the same green color as used in https://www.powerfleet.com/eu/ and remove the ring
When run python -m aura, it does not automatically open a browser window
I think we should also include a docker file so that this solution can be run on any computer
I don't want to confirm anything. Finalise the AI usage doc and all other relevant docs for me
I've also created a GitHub repo here: https://github.com/Yastil/PowerFleet.git
    - You can push the changes
Explain the workflow of someone who wants to use this solution, e.g., do they download it then run docker, etc?
I got the API key, you can use it to test but don't save it anywhere: - [ ] [key removed before commit]
