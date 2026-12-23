// Isolated candidate. Each direction maps participant names to required cases.
yaml: {
	seven: write: publisher: ["declarations"]
	for p in ["four", "five", "six", "seven", "mixed"] {
		"\(p)": read: loader: ["validate"]
	}
}
sqlite: {
	for p in ["v1", "v2", "v3", "v4"] {
		"\(p)": read: validator: ["validate"]
	}
	for p in ["v1", "v2"] {
		"\(p)": write: creator: ["refuse_upgrade"]
	}
	v3: write: creator: ["readback", "reject_malformed_on_readback"]
}
