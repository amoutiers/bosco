package schemas

import (
	"list"
	"strings"
)

// Common reusable definitions across all spec types.
#KebabId:     =~"^[a-z0-9]+(?:-[a-z0-9]+)*$"
#NonEmpty:    string & !=""
#Sentence:    string & strings.MinRunes(5)
#Summary:     string & strings.MinRunes(8)
#NoTodo:      !~"\\b(TODO|TBD|FIXME|XXX)\\b"
#SafeString:  #NonEmpty & #NoTodo
#SafeText:    #Sentence & #NoTodo

#PolicyRule: {
	id:           =~"^POL-[0-9]{2,}$"
	severity:     "must" | "must_not" | "forbid"
	statement:    #SafeText
	enforced_by?: #SafeString
}

#RoleBinding: {
	paths?: [...#SafeString]
	checks: [...#SafeString] & list.MinItems(1)
}

#QualityBudgets: {
    overrides?: [...{
        scope: #SafeString
        owner: #SafeString
        reason: #SafeText
        max_file_lines?: int & >0
        max_nesting_depth?: int & >0
        max_owns_per_spec?: int & >0
        _limit: (max_file_lines != _|_ || max_nesting_depth != _|_ || max_owns_per_spec != _|_) & true
    }]
	max_file_lines?:    int & >0
	max_owns_per_spec?: int & >0
	max_nesting_depth?: int & >0
	indent_width?:      int & >=2
	unowned_ignore_globs?: [...#SafeString]
	budget_ignore_globs?: [...#SafeString]
}

#QualificationCheck: {
    ref: {kind: "file" | "test" | "suite" | "native" | "manual" | "contract" | "visual", target: #SafeString, file?: #SafeString}
    purpose: "mandatory" | "regression" | "diagnostic"
    capabilities: [...#KebabId] & list.UniqueItems
    if purpose == "regression" {
        baseline: =~"^[a-f0-9]{64}$"
        comparator: =~"^[a-f0-9]{64}$"
    }
}

#ProjectBinding: {
    qualification_v2?: [...#QualificationCheck]
    acceptance?: [#SafeString]: {applicable:true} | {applicable:false, reason:#SafeText}
	unmanaged_globs?: [...#SafeString]
	contention_files?: [...#SafeString]
	contract_freeze?: {
		commands?: [...#SafeString]
		notes?:    string & #NoTodo
	}
	quality_budgets?:        #QualityBudgets
	static_analysis_checks?: [...#SafeString]
	roles?: [string]:     #RoleBinding
	placement?: [string]: [...#SafeString] & list.MinItems(1)
}

// 1. Policy specification (*.policy.cue)
// Executable child constraints live inside `#constraints` using open structs (`...`).
#PolicySpec: {
	type:    "policy"
	id:      #KebabId
	summary: #Summary & #NoTodo
	scope:   "global" | "project" | "module"
	owner?:  #SafeString
	inherits?: [...#SafeString]
	rules: [...#PolicyRule] & list.MinItems(1)
	binding?: #ProjectBinding
	notes?:   string & #NoTodo

	// Optional executable CUE refinements inherited by child specs in scope.
	#constraints?: {
		feature?:  {...}
		domain?:   {...}
		contract?: {...}
		schema?:   {...}
		data?:     {...}
		ui?:       {...}
		ops?:      {...}
	}
}

// 2. Feature specification (*.feature.cue)
#Decision: {
	id:        =~"^DEC-[0-9]{2,}$"
	choice:    #SafeText
	rationale: #SafeText
}

#Verification: #Reference | ([...#Reference] & list.MinItems(1) & list.UniqueItems)
#Reference: #SafeString | {
    kind: "file" | "test" | "suite" | "visual" | "manual" | "native"
    target: #SafeString
    file?: #SafeString
}

#Scenario: {
	id:           =~"^SC-[0-9]{2,}$"
	title:        string & strings.MinRunes(3) & #NoTodo
	given:        string & strings.MinRunes(3) & #NoTodo
	when:         string & strings.MinRunes(3) & #NoTodo
	then:         [...string & strings.MinRunes(3) & #NoTodo] & list.MinItems(1)
	verified_by?: #Verification
}

#Requirement: {
    id: =~"^REQ-[0-9]{2,}$"
    statement: #SafeText
    scenarios: [...=~"^SC-[0-9]{2,}$"] & list.MinItems(1)
}

#FeatureSpec: {
    requirements?: [...#Requirement]
	type:        "feature"
	id:          #KebabId
	summary:     #Summary & #NoTodo
	owner:       #SafeString
	problem?:    #SafeText
	user_value?: #SafeText
	decisions?: [...#Decision]
	contracts?: [...#SafeString]
	depends_on?: [...#SafeString]
	offline?: {
		mode:             "required" | "optional" | "not_applicable"
		when_unavailable: #SafeText
	}
	must?: [...#SafeText]
	must_not?: [...#SafeText]
	out_of_scope?: [...string & strings.MinRunes(3) & #NoTodo]
	scenarios: [...#Scenario] & list.MinItems(1)
	done_when: [...#SafeText] & list.MinItems(1)
	notes?:    string & #NoTodo
}

// 3. Domain specification (*.domain.cue)
#Invariant: {
	id:          =~"^INV-[0-9]{2,}$"
	must?:       #SafeText
	must_not?:   #SafeText
	verified_by: #Verification

	// Require at least one normative clause (`must` or `must_not`).
	_hasClause: (must != _|_ || must_not != _|_) & true
}

#Algorithm: {
	name:       string & strings.MinRunes(2) & #NoTodo
	bounds?:    string & #NoTodo
	properties: [...string & strings.MinRunes(3) & #NoTodo] & list.MinItems(1)
}

#Port: {
	name:      string & strings.MinRunes(2) & #NoTodo
	direction: "inbound" | "outbound"
	purpose:   #SafeText
}

#DomainError: {
	code: string & strings.MinRunes(2) & #NoTodo
	when: #SafeText
}

#DomainSpec: {
	type:    "domain"
	id:      #KebabId
	summary: #Summary & #NoTodo
	owner:   #SafeString
	pure?:   bool
	owns:    [...#SafeString] & list.MinItems(1)
	depends_on?: [...#SafeString & !~"\\.(ui|data)\\.cue$"]
	forbids?: [...string & strings.MinRunes(3) & #NoTodo]
	invariants: [...#Invariant] & list.MinItems(1)
	algorithms?: [...#Algorithm]
	ports?: [...#Port]
	errors:    [...#DomainError]
	done_when: [...#SafeText] & list.MinItems(1)
	notes?:    string & #NoTodo
}

// 4. Contract specification (*.contract.cue)
#ContractOperation: {
	name:        string & strings.MinRunes(2) & #NoTodo
	kind:        "command" | "query" | "event" | "rpc" | "cli" | "function"
	input?:      string & #NoTodo
	output?:     string & #NoTodo
	errors?:     [...#SafeString]
	idempotent?: bool
}

#ContractErrorCode: {
	code:    string & strings.MinRunes(2) & #NoTodo
	meaning: #SafeText
}

// Versioned document specification (*.schema.cue)
#DocumentNames: [...#KebabId] & list.MinItems(1) & list.UniqueItems
#WriteCases: {
	[=~"^[a-z][a-z0-9_-]*$"]: "accept" | "reject"
}
#SchemaSpec: {
	type:                 "schema"
	id:                   #KebabId
	summary:              #Summary & #NoTodo
	producer:             #KebabId
	consumers:            #DocumentNames
	owns?:                [...#SafeString]
	depends_on?:          [...#SafeString]
	generated_artifacts?: [...#SafeString]
	compatibility: {
		policy:   "versioned"
		readable: #DocumentNames
		rejected: [...#KebabId] & list.UniqueItems
		notes?:   #SafeText
	}
	current: #KebabId
	write_cases: {
		current:   #WriteCases
		previous?: #WriteCases
	}
	done_when: [...#SafeText] & list.MinItems(1)
	notes?:    #SafeText
}

#ContractSpec: {
	type:      "contract"
	id:        #KebabId
	summary:   #Summary & #NoTodo
	producer:  #SafeString
	consumers: [...#SafeString] & list.MinItems(1)
	transport: "ipc" | "http" | "grpc" | "graphql" | "event" | "cli" | "sdk" | "library"
	owns?: [...#SafeString]
	depends_on?: [...#SafeString]
	generated_artifacts?: [...#SafeString]
	operations: [...#ContractOperation] & list.MinItems(1)
	error_model: {
		format: string & strings.MinRunes(2) & #NoTodo
		codes:  [...#ContractErrorCode]
	}
	compatibility: {
		policy: "coordinated" | "backward_compatible" | "versioned"
		notes?: string & #NoTodo
	}
	must?: [...#SafeText]
	must_not?: [...#SafeText]
	forbids?: [...string & strings.MinRunes(3) & #NoTodo]
	done_when: [...#SafeText] & list.MinItems(1)
	notes?:    string & #NoTodo
}

// 5. Data & Adapter specification (*.data.cue)
#DataSpec: {
	type:        "data"
	id:          #KebabId
	summary:     #Summary & #NoTodo
	owner:       #SafeString
	owns:        [...#SafeString] & list.MinItems(1)
	depends_on?: [...#SafeString]
	source_kind: "database" | "filesystem" | "object_store" | "http_external" | "hardware" | "cache" | "binary_format"
	schema_version?: #SafeString
	migrations?: {
		required: bool
		recovery: #SafeText
	}
	integrity: {
		strategy:   #SafeText
		on_failure: #SafeText
	}
	offline_behavior?: #SafeText
	retry_policy?:     #SafeText
	fixtures?: [...#SafeString]
	must?: [...#SafeText]
	must_not?: [...#SafeText]
	forbids?: [...string & strings.MinRunes(3) & #NoTodo]
	done_when: [...#SafeText] & list.MinItems(1)
	notes?:    string & #NoTodo
}

// 6. UI specification (*.ui.cue)
#UiState: "loading" | "empty" | "error" | "offline" | "ready" | "disabled" | "reduced_motion"

#UiSpec: {
	type:    "ui"
	id:      #KebabId
	summary: #Summary & #NoTodo
	owner:   #SafeString
	owns:    [...#SafeString] & list.MinItems(1)
	contracts?: [...#SafeString]
	depends_on?: [...#SafeString & !~"\\.(domain|data)\\.cue$"]
	states: [...#UiState] & list.MinItems(1)
	design_system_primitives?: [...#SafeString]
	i18n?: bool
	accessibility: [...#SafeText] & list.MinItems(1)
	visual_verification: {
		required:         bool
		catalog_stories?: bool
		viewports?: [...=~"^[0-9]+x[0-9]+$"]
	}
	must?: [...#SafeText]
	must_not?: [...#SafeText]
	forbids?: [...string & strings.MinRunes(3) & #NoTodo]
	done_when: [...#SafeText] & list.MinItems(1)
	notes?:    string & #NoTodo
}

// 7. Operations specification (*.ops.cue)
#OpsSpec: {
	type:             "ops"
	id:               #KebabId
	summary:          #Summary & #NoTodo
	owner:            #SafeString
	owns:             [...#SafeString] & list.MinItems(1)
	depends_on?:      [...#SafeString]
	trigger:          "schedule" | "on_demand" | "event" | "continuous" | "ci"
	idempotency:      #SafeText
	failure_recovery: #SafeText
	inputs?: [...#SafeString]
	outputs?: [...#SafeString]
	secrets?: [...#SafeString]
	limits?: {
		memory?:  #SafeString
		cpu?:     #SafeString
		timeout?: #SafeString
		disk?:    #SafeString
	}
	observability?: [...string & strings.MinRunes(3) & #NoTodo]
	runbook?: [...#SafeText]
	must?: [...#SafeText]
	must_not?: [...#SafeText]
	forbids?: [...string & strings.MinRunes(3) & #NoTodo]
	done_when: [...#SafeText] & list.MinItems(1)
	notes?:    string & #NoTodo
}

#BoscoVersion: "0.3.0"
