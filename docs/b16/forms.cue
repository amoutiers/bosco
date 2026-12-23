package schemas

#Graph: {
	id: #KebabId
	states: [...#KebabId]
	initial: #KebabId
	terminal: [...#KebabId]
	edges: [...{
		id: #KebabId
		from: #KebabId
		to: #KebabId
		event: #KebabId
		scenario: =~"^SC-[0-9]{2,}$"
	}]
}

#WorkflowSpec: {
	type: "workflow"
	feature: =~"^[a-z0-9-]+[.]feature[.]cue$"
	graph: #Graph
}
