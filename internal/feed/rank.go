package feed

import (
	"cmp"
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"slices"
)

const (
	ShardCount  = 3
	CatalogSize = 3000
	K           = 10
)

type Video struct {
	ID    int `json:"id"`
	Score int `json:"score"`
}

// A small integer score range makes ties common and reproducible.
func score(seed, user uint64, id int) int {
	digest := sha256.Sum256([]byte(fmt.Sprintf("%d:%d:%d", seed, user, id)))
	return int(binary.BigEndian.Uint16(digest[:2]) >> 4)
}

func defaultIDs(shard int) []int {
	ids := make([]int, 0, CatalogSize/ShardCount)
	for id := shard + 1; id <= CatalogSize; id += ShardCount {
		ids = append(ids, id)
	}
	return ids
}

func localTop(ids []int, seed, user uint64) []Video {
	videos := make([]Video, 0, len(ids))
	for _, id := range ids {
		videos = append(videos, Video{id, score(seed, user, id)})
	}
	return top10(videos)
}

// top10 sorts its input in place. The same total order must be used at
// both stages, including when videos tie at the cutoff.
func top10(videos []Video) []Video {
	slices.SortFunc(videos, func(a, b Video) int {
		if a.Score != b.Score {
			return cmp.Compare(b.Score, a.Score)
		}
		return cmp.Compare(a.ID, b.ID)
	})
	return videos[:min(K, len(videos))]
}
