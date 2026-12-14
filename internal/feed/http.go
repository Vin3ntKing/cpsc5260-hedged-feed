package feed

import (
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"strconv"
	"time"
)

type shardResponse struct {
	Shard  int     `json:"shard"`
	Videos []Video `json:"videos"`
}

type Result struct {
	Shards     []int   `json:"shards"`
	Videos     []Video `json:"videos"`
	BackupSent bool    `json:"backup_sent,omitempty"`
	BackupWon  bool    `json:"backup_won,omitempty"`
}

func Shard(id int, seed uint64) http.Handler {
	return shardHandler(id, seed, defaultIDs(id))
}

// ShardWithOwners freezes the local video IDs once, before serving requests.
func ShardWithOwners(id int, seed uint64, data []byte) (http.Handler, error) {
	if id < 0 || id >= ShardCount {
		return nil, fmt.Errorf("invalid shard ID %d", id)
	}
	// A null array entry must not silently turn into shard zero.
	var owners []*int
	if err := json.Unmarshal(data, &owners); err != nil {
		return nil, err
	}
	if len(owners) != CatalogSize {
		return nil, fmt.Errorf("expected %d owners, got %d", CatalogSize, len(owners))
	}
	var counts [ShardCount]int
	ids := make([]int, 0, CatalogSize/ShardCount)
	for i, owner := range owners {
		if owner == nil || *owner < 0 || *owner >= ShardCount {
			return nil, fmt.Errorf("invalid owner for video %d", i+1)
		}
		counts[*owner]++
		if *owner == id {
			ids = append(ids, i+1)
		}
	}
	for shard, n := range counts {
		if n != CatalogSize/ShardCount {
			return nil, fmt.Errorf("shard %d owns %d videos, expected %d", shard, n, CatalogSize/ShardCount)
		}
	}
	return shardHandler(id, seed, ids), nil
}

func shardHandler(id int, seed uint64, ids []int) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /candidates", func(w http.ResponseWriter, r *http.Request) {
		user, ok := parseUser(w, r)
		if !ok {
			return
		}
		sendJSON(w, shardResponse{id, localTop(ids, seed, user)})
	})
	return mux
}

func parseUser(w http.ResponseWriter, r *http.Request) (uint64, bool) {
	user, err := strconv.ParseUint(r.URL.Query().Get("user"), 10, 64)
	if err != nil {
		http.Error(w, "expected a non-negative integer user", http.StatusBadRequest)
	}
	return user, err == nil
}

func sendJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(v)
}

// Print the bound address once so the local verifier can use port 0
// without guessing free ports or sleeping for startup.
func Serve(addr string, handler http.Handler) error {
	listener, err := net.Listen("tcp", addr)
	if err != nil {
		return err
	}
	fmt.Println("http://" + listener.Addr().String())
	server := http.Server{Handler: handler, ReadHeaderTimeout: 5 * time.Second}
	return server.Serve(listener)
}
