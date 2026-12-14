package feed

import (
	"encoding/json"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
)

func TestShardWithOwners(t *testing.T) {
	// Rotate every video by one shard. Shard 2 must serve the old shard 1.
	data := []byte("[" + strings.Repeat("1,2,0,", CatalogSize/ShardCount-1) + "1,2,0]")
	h, err := ShardWithOwners(2, 5260, data)
	if err != nil {
		t.Fatal(err)
	}
	clear(data)
	want := localTop(defaultIDs(1), 5260, 42)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("POST", "/candidates?user=42", nil))
	var got shardResponse
	if err := json.Unmarshal(w.Body.Bytes(), &got); err != nil {
		t.Fatal(err)
	}
	if got.Shard != 2 || !slices.Equal(got.Videos, want) {
		t.Fatalf("got %+v, want shard 2 with %v", got, want)
	}
}

func TestRejectInvalidOwners(t *testing.T) {
	rest := ",1,2" + strings.Repeat(",0,1,2", CatalogSize/ShardCount-1) + "]"
	for name, input := range map[string]string{
		"null array":              "null",
		"short":                   "[0,1,2]",
		"long":                    "[0,0" + rest,
		"null owner":              "[null" + rest,
		"negative":                "[-1" + rest,
		"out of range":            "[3" + rest,
		"fractional":              "[0.5" + rest,
		"trailing data":           "[0" + rest + "[]",
		"unbalanced other shards": "[1" + rest,
	} {
		if _, err := ShardWithOwners(2, 5260, []byte(input)); err == nil {
			t.Errorf("accepted %s", name)
		}
	}
}
