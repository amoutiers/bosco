// Product claims, without test IDs. All listed consumers share the read set.
yaml: {
	producer:  "publisher"
	consumers: ["loader"]
	compatibility: {
		policy:   "versioned"
		readable: ["four", "six", "seven"]
		rejected: ["five", "mixed"]
	}
	current:    "seven"
	production: "declarations"
}
sqlite: {
	producer:  "creator"
	consumers: ["validator"]
	compatibility: {
		policy:   "versioned"
		readable: ["v1", "v2", "v3"]
		rejected: ["v4"]
	}
	current:    "v3"
	production: "create"
}
