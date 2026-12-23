package pilot

import "list"

#Name:  =~"^[a-z][a-z0-9_-]*$"
#Names: [...#Name] & list.MinItems(1) & list.UniqueItems
#Format: {
	type:      "schema" | "contract"
	variant?:  "document"
	id:        #Name
	summary:   string
	done_when: [...string] & list.MinItems(1)
	producer:  #Name
	consumers: #Names
	compatibility: {
		policy:   "versioned"
		readable: #Names
		rejected: [...#Name] & list.UniqueItems
	}
	current:    #Name
	production: "declarations" | "create"
}
#Document: #Format & {type: "contract", variant: "document"}
#Schema:   #Format & {type: "schema", variant?: _|_}
