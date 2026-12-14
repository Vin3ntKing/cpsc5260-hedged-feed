package feed

import (
	"slices"
	"testing"
)

func TestTop10(t *testing.T) {
	// A tie crosses the 10th/11th boundary. ID 1 loses on score,
	// and 11 loses to 10 on ID, even though it appears earlier.
	in := []Video{{11, 1}, {1, 0}, {8, 3}, {3, 8}, {7, 4}, {6, 5}, {4, 7}, {9, 2}, {5, 6}, {2, 9}, {10, 1}, {12, 10}}
	want := []Video{{12, 10}, {2, 9}, {3, 8}, {4, 7}, {5, 6}, {6, 5}, {7, 4}, {8, 3}, {9, 2}, {10, 1}}
	if got := top10(in); !slices.Equal(got, want) {
		t.Fatalf("got %v, want %v", got, want)
	}
	if got := top10([]Video{{3, 5}, {1, 5}, {2, 6}}); !slices.Equal(got, []Video{{2, 6}, {1, 5}, {3, 5}}) {
		t.Fatalf("short list: %v", got)
	}
}

func TestLocalTop(t *testing.T) {
	for shard := range ShardCount {
		got := localTop(defaultIDs(shard), 5260, 1)
		if len(got) != K {
			t.Fatalf("shard %d returned %d candidates", shard, len(got))
		}
		for i, v := range got {
			if v.ID < 1 || v.ID > CatalogSize || (v.ID-1)%ShardCount != shard {
				t.Fatalf("shard %d does not own %v", shard, v)
			}
			if i > 0 {
				prev := got[i-1]
				if prev.Score < v.Score || (prev.Score == v.Score && prev.ID >= v.ID) {
					t.Fatalf("out of order or repeated: %v", got)
				}
			}
		}
	}
}
