package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

// Issue fields are declared in the same order Python writes them so that
// encoding/json (which respects declaration order) produces the right output.
type Issue struct {
	ID          string     `json:"id"`
	Title       string     `json:"title"`
	Desc        string     `json:"description"`
	Priority    int        `json:"priority"`
	IssueType   string     `json:"issue_type"`
	Status      string     `json:"status"`
	Assignee    string     `json:"assignee"`
	Labels      []string   `json:"labels"`
	Deps        []string   `json:"deps"`
	CreatedAt   string     `json:"created_at,omitempty"`
	Parent      string     `json:"parent,omitempty"`
	Links       [][]string `json:"links,omitempty"`
	Notes       string     `json:"notes,omitempty"`
	Comments    []Comment  `json:"comments,omitempty"`
	CloseReason *string    `json:"close_reason,omitempty"`
	ClosedAt    string     `json:"closed_at,omitempty"`

	Metadata map[string]json.RawMessage `json:"metadata,omitempty"`
}

type Dependency struct {
	ID             string `json:"id"`
	Title          string `json:"title"`
	Status         string `json:"status"`
	DependencyType string `json:"dependency_type"`
}

func dependency(db *DB, id, kind string) Dependency {
	dep := Dependency{ID: id, DependencyType: kind}
	if target, ok := db.I.get(id); ok {
		dep.Title = target.Title
		dep.Status = target.Status
	}
	return dep
}

func dependencies(db *DB, issue *Issue) []Dependency {
	deps := []Dependency{}
	for _, id := range issue.Deps {
		deps = append(deps, dependency(db, id, "blocks"))
	}
	for _, link := range issue.Links {
		deps = append(deps, dependency(db, link[0], link[1]))
	}
	return deps
}

type Comment struct {
	Text string `json:"text"`
}

// OrderedIssues preserves insertion order, which Go maps do not guarantee.
type OrderedIssues struct {
	keys []string
	byID map[string]*Issue
}

type DB struct {
	N    int
	I    *OrderedIssues
	Kids map[string]int
	Mem  map[string]string
}

// ── helpers ───────────────────────────────────────────────────────────────────

// opt returns the value immediately after the first exact match of flag in
// args, or def if flag is absent. Matches the Python fake's opt().
func opt(args []string, flag, def string) string {
	for i, a := range args {
		if a == flag && i+1 < len(args) {
			return args[i+1]
		}
	}
	return def
}

// optMaybe is like opt but reports whether the flag was found.
func optMaybe(args []string, flag string) (string, bool) {
	for i, a := range args {
		if a == flag && i+1 < len(args) {
			return args[i+1], true
		}
	}
	return "", false
}

// hasFlag reports whether flag appears anywhere in args.
func firstArg(args []string) string {
	if len(args) == 0 {
		return ""
	}
	return args[0]
}

func hasFlag(args []string, flag string) bool {
	for _, a := range args {
		if a == flag {
			return true
		}
	}
	return false
}

var metadataFlags = []string{"--metadata", "--set-metadata", "--unset-metadata"}

var helpLines = map[string][]string{
	"create": {"-d <text>", "-p <priority>", "-t <type>", "-l <labels>", "--parent <id>",
		"--metadata <json object>"},
	"update": {"--title <text>", "--status <status>", "--assignee <name>", "--claim",
		"--append-notes <text>", "--notes <text>", "-d, --description <text>", "--set-metadata <k=v>",
		"--unset-metadata <k>"},
}

func fail(msg string) {
	fmt.Fprintln(os.Stderr, msg)
	exit(1)
}

// values returns every value following an exact match of flag, in order.
func values(args []string, flag string) []string {
	var out []string
	for i, a := range args {
		if a == flag && i+1 < len(args) {
			out = append(out, args[i+1])
		}
	}
	return out
}

// metadataValue is the JSON text stored for --set-metadata. Like real bd 1.3.1, a value
// that is valid JSON is stored typed (true becomes the boolean true); anything else,
// including a quoted string (its quotes stay), is stored as the string it is.
func metadataValue(v string) json.RawMessage {
	if json.Valid([]byte(v)) && !strings.HasPrefix(strings.TrimSpace(v), `"`) {
		var buf bytes.Buffer
		if json.Compact(&buf, []byte(v)) == nil {
			return json.RawMessage(buf.Bytes())
		}
	}
	b, _ := jsonNoHTML(v)
	return json.RawMessage(b)
}

// hasAnyLabel reports whether have contains at least one of want.
func hasAnyLabel(have, want []string) bool {
	for _, h := range have {
		for _, w := range want {
			if h == w {
				return true
			}
		}
	}
	return false
}

// jsonNoHTML encodes v to compact JSON with HTML escaping disabled.
// Go's default encoder escapes <, >, & as \uXXXX; Python's json does not.
func jsonNoHTML(v any) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(v); err != nil {
		return nil, err
	}
	b := buf.Bytes()
	// Encode always appends a trailing newline.
	if len(b) > 0 && b[len(b)-1] == '\n' {
		b = b[:len(b)-1]
	}
	return b, nil
}

// ensureASCII walks JSON bytes and escapes any non-ASCII code point inside a
// JSON string as \uXXXX (or a surrogate pair), matching Python ensure_ascii.
// It only touches string contents; keys and structure are left as-is.
func ensureASCII(data []byte) []byte {
	out := make([]byte, 0, len(data))
	inStr := false
	i := 0
	for i < len(data) {
		c := data[i]
		if inStr {
			switch {
			case c == '\\':
				// Copy the escape leader and the next byte verbatim.
				out = append(out, c)
				i++
				if i < len(data) {
					out = append(out, data[i])
					i++
				}
			case c == '"':
				inStr = false
				out = append(out, c)
				i++
			case c >= 0x80:
				// Multi-byte UTF-8 sequence: decode and emit \uXXXX.
				r, size := utf8.DecodeRune(data[i:])
				i += size
				if r <= 0xFFFF {
					out = fmt.Appendf(out, "\\u%04x", r)
				} else {
					// Supplementary plane: emit a surrogate pair.
					r -= 0x10000
					high := 0xD800 + (r >> 10)
					low := 0xDC00 + (r & 0x3FF)
					out = fmt.Appendf(out, "\\u%04x\\u%04x", high, low)
				}
			default:
				out = append(out, c)
				i++
			}
		} else {
			if c == '"' {
				inStr = true
			}
			out = append(out, c)
			i++
		}
	}
	return out
}

// ── OrderedIssues ─────────────────────────────────────────────────────────────

func newOrderedIssues() *OrderedIssues {
	return &OrderedIssues{byID: make(map[string]*Issue)}
}

func (oi *OrderedIssues) set(id string, issue *Issue) {
	if _, ok := oi.byID[id]; !ok {
		oi.keys = append(oi.keys, id)
	}
	oi.byID[id] = issue
}

func (oi *OrderedIssues) get(id string) (*Issue, bool) {
	issue, ok := oi.byID[id]
	return issue, ok
}

// values returns all issues in insertion order.
func (oi *OrderedIssues) values() []*Issue {
	out := make([]*Issue, len(oi.keys))
	for i, k := range oi.keys {
		out[i] = oi.byID[k]
	}
	return out
}

// UnmarshalJSON parses the "i" object while preserving key order.
func (oi *OrderedIssues) UnmarshalJSON(data []byte) error {
	dec := json.NewDecoder(bytes.NewReader(data))
	tok, err := dec.Token()
	if err != nil {
		return err
	}
	if tok != json.Delim('{') {
		return fmt.Errorf("expected {, got %v", tok)
	}
	oi.byID = make(map[string]*Issue)
	for dec.More() {
		tok, err = dec.Token()
		if err != nil {
			return err
		}
		key, ok := tok.(string)
		if !ok {
			return fmt.Errorf("expected string key")
		}
		var issue Issue
		if err = dec.Decode(&issue); err != nil {
			return err
		}
		oi.keys = append(oi.keys, key)
		oi.byID[key] = &issue
	}
	_, err = dec.Token() // closing }
	return err
}

// MarshalJSON writes the issue map in insertion order.
func (oi *OrderedIssues) MarshalJSON() ([]byte, error) {
	var buf bytes.Buffer
	buf.WriteByte('{')
	for i, key := range oi.keys {
		if i > 0 {
			buf.WriteByte(',')
		}
		kb, err := jsonNoHTML(key)
		if err != nil {
			return nil, err
		}
		buf.Write(kb)
		buf.WriteByte(':')
		vb, err := jsonNoHTML(oi.byID[key])
		if err != nil {
			return nil, err
		}
		buf.Write(vb)
	}
	buf.WriteByte('}')
	return buf.Bytes(), nil
}

// ── DB ────────────────────────────────────────────────────────────────────────

func newDB() *DB {
	return &DB{
		I:    newOrderedIssues(),
		Kids: make(map[string]int),
	}
}

func (db *DB) UnmarshalJSON(data []byte) error {
	var raw struct {
		N    int               `json:"n"`
		I    *OrderedIssues    `json:"i"`
		Kids map[string]int    `json:"kids"`
		Mem  map[string]string `json:"mem"`
	}
	// Pre-initialise so the token decoder has a receiver for UnmarshalJSON.
	raw.I = newOrderedIssues()
	if err := json.Unmarshal(data, &raw); err != nil {
		return err
	}
	db.N = raw.N
	db.I = raw.I
	if db.I == nil {
		db.I = newOrderedIssues()
	}
	db.Kids = raw.Kids
	if db.Kids == nil {
		db.Kids = make(map[string]int)
	}
	db.Mem = raw.Mem
	return nil
}

// MarshalJSON writes n, i, kids in that order, then mem only when present.
func (db *DB) MarshalJSON() ([]byte, error) {
	ib, err := db.I.MarshalJSON()
	if err != nil {
		return nil, err
	}
	kb, err := jsonNoHTML(db.Kids)
	if err != nil {
		return nil, err
	}

	var buf bytes.Buffer
	fmt.Fprintf(&buf, `{"n":%d,"i":`, db.N)
	buf.Write(ib)
	buf.WriteString(`,"kids":`)
	buf.Write(kb)

	if db.Mem != nil {
		mb, err := jsonNoHTML(db.Mem)
		if err != nil {
			return nil, err
		}
		buf.WriteString(`,"mem":`)
		buf.Write(mb)
	}
	buf.WriteByte('}')
	return buf.Bytes(), nil
}

// ── I/O ───────────────────────────────────────────────────────────────────────

// out marshals v to JSON (no HTML escaping, ensure_ascii) and prints it.
func out(v any) {
	data, err := jsonNoHTML(v)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		exit(1)
	}
	fmt.Println(string(ensureASCII(data)))
}

func loadDB(path string) *DB {
	db := newDB()
	data, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return db
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		exit(1)
	}
	if err = json.Unmarshal(data, db); err != nil {
		fmt.Fprintln(os.Stderr, err)
		exit(1)
	}
	return db
}

// Concurrent orch processes share the store: whole invocations are serialised
// with an O_EXCL lock file (portable, released by exit) and writes are atomic.
var lockPath string

func lock(path string) {
	lockPath = path
	deadline := time.Now().Add(30 * time.Second)
	for {
		f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o644)
		if err == nil {
			f.Close()
			return
		}
		if time.Now().After(deadline) { // stale lock from a killed process
			os.Remove(path)
			deadline = time.Now().Add(30 * time.Second)
		}
		time.Sleep(5 * time.Millisecond)
	}
}

func unlock() {
	if lockPath != "" {
		os.Remove(lockPath)
		lockPath = ""
	}
}

func exit(code int) {
	unlock()
	os.Exit(code)
}

func writeAtomic(path string, data []byte) error {
	tmp := fmt.Sprintf("%s.%d.tmp", path, os.Getpid())
	if err := os.WriteFile(tmp, data, 0o644); err != nil {
		return err
	}
	if err := os.Rename(tmp, path); err != nil {
		os.Remove(tmp)
		return err
	}
	return nil
}

func saveDB(db *DB, path string) {
	compact, err := db.MarshalJSON()
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		exit(1)
	}
	compact = ensureASCII(compact)
	var indented bytes.Buffer
	if err = json.Indent(&indented, compact, "", " "); err != nil {
		fmt.Fprintln(os.Stderr, err)
		exit(1)
	}
	if err = writeAtomic(path, indented.Bytes()); err != nil {
		fmt.Fprintln(os.Stderr, err)
		exit(1)
	}
}

// ── main ──────────────────────────────────────────────────────────────────────

func main() {
	// Filter --json from argv, matching the Python fake exactly.
	args := make([]string, 0, len(os.Args)-1)
	for _, a := range os.Args[1:] {
		if a != "--json" {
			args = append(args, a)
		}
	}
	if len(args) == 1 && args[0] == "version" {
		fmt.Println("bd version 1.3.1 (fake)")
		exit(0)
	}
	// help is answered without a database, like `version`
	if lines, ok := helpLines[firstArg(args)]; ok && hasFlag(args, "--help") {
		fmt.Printf("Usage: bd %s [flags]\n\nFlags:\n", args[0])
		for _, line := range lines {
			if os.Getenv("ORCH_FAKE_BD_NO_METADATA") != "" && (strings.HasPrefix(line, "--metadata") ||
				strings.HasPrefix(line, "--set-metadata") || strings.HasPrefix(line, "--unset-metadata")) {
				continue
			}
			fmt.Println("  " + line)
		}
		return
	}

	bdir := os.Getenv("BEADS_DIR")
	if bdir == "" {
		fmt.Fprintln(os.Stderr, "BEADS_DIR not set")
		exit(1)
	}
	if logPath := os.Getenv("FAKE_BD_LOG"); logPath != "" {
		log, err := os.OpenFile(logPath, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			exit(1)
		}
		err = json.NewEncoder(log).Encode(struct {
			Argv     []string `json:"argv"`
			BeadsDir string   `json:"beads_dir"`
		}{args, bdir})
		log.Close()
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			exit(1)
		}
	}
	if fail := os.Getenv("FAKE_BD_FAIL"); fail != "" && strings.Contains(strings.Join(args, " "), fail) {
		fmt.Fprintln(os.Stderr, "fake bd: forced failure")
		exit(1)
	}
	if err := os.MkdirAll(bdir, 0o755); err != nil {
		fmt.Fprintln(os.Stderr, err)
		exit(1)
	}

	// prefix = basename of BEADS_DIR's parent (trailing separators stripped).
	stripped := strings.TrimRight(bdir, "/\\")
	prefix := filepath.Base(filepath.Dir(stripped))
	dbf := filepath.Join(bdir, "db.json")
	lock(filepath.Join(bdir, "db.lock"))
	defer unlock()
	db := loadDB(dbf)

	if len(args) == 0 {
		fmt.Println("ok")
		return
	}
	cmd := args[0]

	noMetadata := os.Getenv("ORCH_FAKE_BD_NO_METADATA") != ""
	if noMetadata {
		for _, a := range args {
			for _, flag := range metadataFlags {
				if a == flag || strings.HasPrefix(a, flag+"=") {
					fail("unknown flag: " + flag)
				}
			}
		}
	}
	switch cmd {

	case "create":
		if len(args) < 2 {
			fmt.Fprintln(os.Stderr, "create: title required")
			exit(1)
		}
		var id string
		if parentVal, ok := optMaybe(args, "--parent"); ok && parentVal != "" {
			db.Kids[parentVal]++
			id = fmt.Sprintf("%s.%d", parentVal, db.Kids[parentVal])
		} else {
			db.N++
			id = fmt.Sprintf("%s-%03x", prefix, db.N)
		}
		labels := []string{}
		if lStr := opt(args, "-l", ""); lStr != "" {
			for _, l := range strings.Split(lStr, ",") {
				if l != "" {
					labels = append(labels, l)
				}
			}
		}
		prio, _ := strconv.Atoi(opt(args, "-p", "2"))
		issue := &Issue{
			ID:        id,
			Title:     args[1],
			Desc:      opt(args, "-d", ""),
			Priority:  prio,
			IssueType: opt(args, "-t", "task"),
			Status:    "open",
			Labels:    labels,
			Deps:      []string{},
			CreatedAt: fmt.Sprintf("2026-01-01T00:00:%02d.%03dZ", len(db.I.keys)/1000, len(db.I.keys)%1000),
		}
		if parentVal, ok := optMaybe(args, "--parent"); ok && parentVal != "" {
			issue.Parent = parentVal
		}
		if raw, ok := optMaybe(args, "--metadata"); ok {
			var meta map[string]json.RawMessage
			if err := json.Unmarshal([]byte(raw), &meta); err != nil {
				if json.Valid([]byte(raw)) {
					fail("create: --metadata must be a JSON object")
				}
				fail("create: --metadata is not valid JSON")
			}
			if meta == nil {
				fail("create: --metadata must be a JSON object")
			}
			if len(meta) > 0 {
				issue.Metadata = meta
			}
		}
		db.I.set(id, issue)
		saveDB(db, dbf)
		out(issue)

	case "show":
		ids := []string{}
		for _, x := range args[1:] {
			if !strings.HasPrefix(x, "--") {
				ids = append(ids, x)
			}
		}
		if len(ids) == 0 {
			fmt.Fprintln(os.Stderr, "show: id required")
			exit(1)
		}
		shown := []any{}
		for _, id := range ids {
			issue, ok := db.I.get(id)
			if !ok {
				exit(1)
			}
			dependents := []Dependency{}
			for _, other := range db.I.values() {
				if other.ID == issue.ID {
					continue
				}
				for _, dep := range dependencies(db, other) {
					if dep.ID == issue.ID {
						dependents = append(dependents, dependency(db, other.ID, dep.DependencyType))
					}
				}
			}
			shown = append(shown, struct {
				*Issue
				Dependencies []Dependency `json:"dependencies"`
				Dependents   []Dependency `json:"dependents"`
			}{issue, dependencies(db, issue), dependents})
		}
		out(shown)

	case "comments":
		if len(args) < 2 || args[1] != "add" {
			fmt.Println("ok")
			return
		}
		issue, ok := db.I.get(args[2])
		if !ok {
			exit(1)
		}
		comment := Comment{Text: args[3]}
		issue.Comments = append(issue.Comments, comment)
		saveDB(db, dbf)
		out(comment)

	case "update":
		if len(args) < 2 {
			fmt.Fprintln(os.Stderr, "update: id required")
			exit(1)
		}
		issue, ok := db.I.get(args[1])
		if !ok {
			fmt.Fprintf(os.Stderr, "issue not found: %s\n", args[1])
			exit(1)
		}
		claim := hasFlag(args, "--claim")
		actor := os.Getenv("BEADS_ACTOR")
		if actor == "" {
			actor = "fake"
		}
		if claim && issue.Status == "in_progress" && issue.Assignee != "" && issue.Assignee != actor {
			fmt.Fprintf(os.Stderr, "already claimed by %s\n", issue.Assignee)
			exit(1)
		}
		issue.Title = opt(args, "--title", issue.Title)
		issue.Status = opt(args, "--status", issue.Status)
		issue.Parent = opt(args, "--parent", issue.Parent)
		issue.Assignee = opt(args, "--assignee", issue.Assignee)
		for _, arg := range args {
			if strings.HasPrefix(arg, "--assignee=") {
				issue.Assignee = strings.SplitN(arg, "=", 2)[1]
			}
		}
		for _, flag := range []string{"--priority", "-p"} {
			if v, ok := optMaybe(args, flag); ok {
				pr, err := strconv.Atoi(v)
				if err != nil || pr < 0 || pr > 4 {
					fail("update: priority must be 0-4")
				}
				issue.Priority = pr
			}
		}
		for _, flag := range []string{"--description", "-d"} {
			if desc, ok := optMaybe(args, flag); ok {
				issue.Desc = desc
			}
		}
		sets, unsets := values(args, "--set-metadata"), values(args, "--unset-metadata")
		for _, kv := range sets {
			k, v, found := strings.Cut(kv, "=")
			if !found {
				fail("update: --set-metadata needs key=value")
			}
			if issue.Metadata == nil {
				issue.Metadata = map[string]json.RawMessage{}
			}
			issue.Metadata[k] = metadataValue(v)
		}
		for _, k := range unsets {
			delete(issue.Metadata, k)
		}
		if len(issue.Metadata) == 0 {
			issue.Metadata = nil
		}
		if hasFlag(args, "--claim") {
			issue.Assignee = actor
			issue.Status = "in_progress"
		}
		if notes, ok := optMaybe(args, "--notes"); ok {
			issue.Notes = notes
		}
		if notes, ok := optMaybe(args, "--append-notes"); ok && notes != "" {
			if issue.Notes == "" {
				issue.Notes = notes
			} else {
				issue.Notes += "\n" + notes
			}
		}
		saveDB(db, dbf)

	case "reopen":
		if len(args) < 2 {
			fmt.Fprintln(os.Stderr, "reopen: id required")
			exit(1)
		}
		issue, ok := db.I.get(args[1])
		if !ok {
			fmt.Fprintf(os.Stderr, "issue not found: %s\n", args[1])
			exit(1)
		}
		issue.Status = "open"
		saveDB(db, dbf)

	case "close", "supersede":
		var replacement string
		if cmd == "supersede" {
			var ok bool
			replacement, ok = optMaybe(args, "--with")
			if !ok {
				fmt.Fprintln(os.Stderr, "supersede: --with required")
				exit(1)
			}
		}
		if len(args) < 2 {
			fmt.Fprintf(os.Stderr, "%s: id required\n", cmd)
			exit(1)
		}
		issue, ok := db.I.get(args[1])
		if !ok {
			fmt.Fprintf(os.Stderr, "issue not found: %s\n", args[1])
			exit(1)
		}
		if cmd == "supersede" {
			if _, ok := db.I.get(replacement); !ok {
				fmt.Fprintf(os.Stderr, "issue not found: %s\n", replacement)
				exit(1)
			}
		}
		for _, child := range db.I.values() {
			if strings.HasPrefix(child.ID, args[1]+".") && child.Status != "closed" {
				fmt.Fprintln(os.Stderr, "cannot close: open child issues")
				exit(1)
			}
		}
		issue.Status = "closed"
		if cmd == "supersede" {
			issue.Links = append(issue.Links, []string{replacement, "supersedes"})
		} else {
			if reason, ok := optMaybe(args, "--reason"); ok {
				issue.CloseReason = &reason
			}
			now, ok := os.LookupEnv("FAKE_BD_NOW")
			if !ok {
				now = time.Now().UTC().Format("2006-01-02T15:04:05Z")
			}
			issue.ClosedAt = now
		}
		saveDB(db, dbf)

	case "label":
		if len(args) < 4 {
			fmt.Fprintln(os.Stderr, "label: add|remove <id> <label> required")
			exit(1)
		}
		issue, ok := db.I.get(args[2])
		if !ok {
			fmt.Fprintf(os.Stderr, "issue not found: %s\n", args[2])
			exit(1)
		}
		label := args[3]
		switch args[1] {
		case "add":
			found := false
			for _, l := range issue.Labels {
				if l == label {
					found = true
					break
				}
			}
			if !found {
				issue.Labels = append(issue.Labels, label)
			}
		case "remove":
			for i, l := range issue.Labels {
				if l == label {
					issue.Labels = append(issue.Labels[:i], issue.Labels[i+1:]...)
					break
				}
			}
		}
		saveDB(db, dbf)

	case "dep":
		if len(args) < 4 {
			fmt.Fprintln(os.Stderr, "dep: <verb> <id> <dep> required")
			exit(1)
		}
		depType := opt(args, "--type", "blocks")
		issue, ok := db.I.get(args[2])
		if !ok {
			fmt.Fprintf(os.Stderr, "issue not found: %s\n", args[2])
			exit(1)
		}
		if depType == "blocks" {
			issue.Deps = append(issue.Deps, args[3])
		} else {
			issue.Links = append(issue.Links, []string{args[3], depType})
		}
		saveDB(db, dbf)

	case "memories":
		if db.Mem == nil {
			out(map[string]string{})
		} else {
			out(db.Mem)
		}

	case "remember":
		if len(args) < 2 {
			fmt.Fprintln(os.Stderr, "remember: value required")
			exit(1)
		}
		if db.Mem == nil {
			db.Mem = make(map[string]string)
		}
		db.Mem[opt(args, "--key", "")] = args[1]
		saveDB(db, dbf)

	case "ready":
		all := db.I.values()
		ready := make([]*Issue, 0)
		for _, issue := range all {
			if issue.Status != "open" || issue.IssueType == "epic" {
				continue
			}
			depsOK := true
			for _, depID := range issue.Deps {
				dep, ok := db.I.get(depID)
				if !ok || dep.Status != "closed" {
					depsOK = false
					break
				}
			}
			if depsOK {
				ready = append(ready, issue)
			}
		}
		sort.SliceStable(ready, func(i, j int) bool {
			return ready[i].Priority < ready[j].Priority
		})
		out(ready)

	case "list":
		all := db.I.values()
		result := make([]*Issue, 0)
		want := []string{}
		for _, l := range strings.Split(opt(args, "--label-any", ""), ",") {
			if l != "" {
				want = append(want, l)
			}
		}
		showAll := hasFlag(args, "--all")
		label, filterLabel := optMaybe(args, "--label")
		for _, issue := range all {
			if !showAll && issue.Status == "closed" {
				continue
			}
			if len(want) > 0 && !hasAnyLabel(issue.Labels, want) {
				continue
			}
			if filterLabel && !hasAnyLabel(issue.Labels, []string{label}) {
				continue
			}
			result = append(result, issue)
		}
		out(result)

	default:
		fmt.Println("ok")
	}
}
