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
	mux := http.NewServeMux()
	mux.HandleFunc("POST /candidates", func(w http.ResponseWriter, r *http.Request) {
		user, ok := parseUser(w, r)
		if !ok {
			return
		}
		sendJSON(w, shardResponse{id, localTop(id, seed, user)})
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
