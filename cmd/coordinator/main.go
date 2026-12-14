package main

import (
	"flag"
	"log"
	"net/http"
	"strings"
	"time"

	"github.com/Vin3ntKing/cpsc5260-hedged-feed/internal/feed"
)

func main() {
	listen := flag.String("listen", "127.0.0.1:8080", "listen address")
	shards := flag.String("shards", "", "comma-separated shard URLs in ID order")
	cutoff := flag.Duration("cutoff", 500*time.Millisecond, "time allowed for collecting shard responses")
	replica := flag.String("replica", "", "optional URL of the shard 2 replica")
	after := flag.Duration("hedge-after", 10*time.Millisecond, "wait before one backup to the replica")
	flag.Parse()
	urls := strings.Split(*shards, ",")
	var handler http.Handler
	var err error
	if *replica == "" {
		handler, err = feed.Coordinator(urls, *cutoff)
	} else {
		handler, err = feed.CoordinatorWithBackup(urls, *cutoff, *replica, *after)
	}
	if err != nil {
		log.Fatal(err)
	}
	log.Fatal(feed.Serve(*listen, handler))
}
