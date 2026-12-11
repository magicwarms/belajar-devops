package main

import (
	"app/middlewares"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"
)

func main() {
	mainGinHandler := gin.Default()

	mainGinHandler.Use(middlewares.SecurityHeaders())

	mainGinHandler.GET("/ping", func(ctx *gin.Context) {
		ctx.JSON(http.StatusOK, gin.H{
			"message": "pong",
		})
	})

	s := &http.Server{
		Addr:           ":9000",
		Handler:        mainGinHandler,
		ReadTimeout:    10 * time.Second,
		WriteTimeout:   10 * time.Second,
		MaxHeaderBytes: 1 << 20,
	}
	s.ListenAndServe()
}
