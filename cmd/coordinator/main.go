package main

import (
	"flag"
	"log"
	"strings"
	"time"

	"github.com/Vin3ntKing/cpsc5260-hedged-feed/internal/feed"
)

func main() {
	listen := flag.String("listen", "127.0.0.1:8080", "listen address")
	shards := flag.String("shards", "", "comma-separated shard URLs in ID order")
	cutoff := flag.Duration("cutoff", 500*time.Millisecond, "time allowed for collecting shard responses")
	flag.Parse()
	handler, err := feed.Coordinator(strings.Split(*shards, ","), *cutoff)
	if err != nil {
		log.Fatal(err)
	}
	log.Fatal(feed.Serve(*listen, handler))
}
